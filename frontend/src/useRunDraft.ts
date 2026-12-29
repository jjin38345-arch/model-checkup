import { computed, onMounted, onScopeDispose, reactive, ref, shallowRef, watch } from 'vue'
import { api, newRequestId } from './api'
import type { Catalog, EffortLevels, ModelCache, Preview, Profile, Protocol, RetestDraft, RunConfig, TestPreset } from './types'
import { errorMessage } from './utils'

export const PELICAN = 'svg.pelican'
export const PELICAN_LIMITS = [32768, 16384, 8192] as const
const NEW_LIMIT = PELICAN_LIMITS[0]
const LEGACY_LIMIT = PELICAN_LIMITS[2]
export const MAX_MODELS = 8

interface DraftProps {
  profiles: Profile[]
  catalog: Catalog | null
  retestDraft?: RetestDraft | null
  active?: boolean
}
interface DraftEvents {
  modelsChanged: () => void
  draftConsumed: () => void
  started: (id: string) => void
}

// 只复制表单可复用的字段，不让运行来源、校验码、服务地址或确认信息进入方案。
export function presetConfig(config: RunConfig): RunConfig {
  const { profile_id, models, case_ids, repeats, concurrency, max_output_tokens, context_size, judge, reasoning_effort } = config
  const result: RunConfig = { profile_id, models: [...models], case_ids: [...case_ids], repeats, concurrency, max_output_tokens, context_size }
  if (judge) result.judge = { profile_id: judge.profile_id, model: judge.model }
  if (case_ids.includes(PELICAN)) result.case_output_limits = { [PELICAN]: config.case_output_limits?.[PELICAN] ?? LEGACY_LIMIT }
  const efforts = Object.create(null) as Record<string, string>
  for (const model of models) {
    const value = reasoning_effort?.[model]
    if (value && reasoning_effort && Object.hasOwn(reasoning_effort, model)) efforts[model] = value
  }
  if (Object.keys(efforts).length) result.reasoning_effort = efforts
  return result
}

// 显示、提交始终使用原模型名，只有查询推理档位时按路由名 / 基础型号依次匹配。
export function effortChoices(model: string, protocol: Protocol, levels: EffortLevels | null) {
  if (!levels) return { known: false, options: [] as string[] }
  const name = model.trim().toLowerCase()
  const base = name.slice(name.lastIndexOf('/') + 1).split(':')[0]
  const key = [name, base].find(id => Object.hasOwn(levels.models, id))
  const all = key === undefined ? levels.levels : levels.models[key]
  return { known: key !== undefined, options: protocol === 'messages' ? all.filter(level => levels.messages.includes(level)) : all }
}

// 旧连接的版本号可能为空；列表缓存、探活记录不属于连接身份。
function connectionKey(profile?: Profile | null) {
  return profile ? JSON.stringify([profile.id, profile.name, profile.protocol, profile.base_url, profile.masked, profile.connection_version ?? null]) : ''
}

// 与运行接口一致，按 Unicode 码点而非 UTF-16 长度计数；也不接受不可见控制字符。
export function validModelId(id: string) {
  return !!id.trim() && [...id].length <= 200 && !/[\p{Cc}\p{Cf}\p{Cs}]/u.test(id)
}

export function useRunDraft(props: DraftProps, events: DraftEvents) {
  const profileId = ref('')
  const selectedModels = ref<string[]>([])
  const modelSearch = ref('')
  const caseIds = ref<string[]>([])
  const repeats = ref(1)
  const maxOutput = ref<number | ''>(2048)
  const pelicanLimit = ref<number>(NEW_LIMIT)
  const concurrency = ref(1)
  const contextSize = ref<4096 | 8192>(4096)
  const reasoningEfforts = ref<Record<string, string>>(Object.create(null))
  const effortLevels = shallowRef<EffortLevels | null>(null)
  const effortError = ref('')
  const watermarkMode = ref<'random' | 'custom'>('random')
  const watermarkValue = ref('')
  const judgeEnabled = ref(false)
  const judgeProfile = ref('')
  const judgeModel = ref('')
  const source = shallowRef<RetestDraft | null>(null)
  const hasPelican = computed(() => caseIds.value.includes(PELICAN))
  const selectedCases = computed(() => props.catalog?.cases.filter(c => caseIds.value.includes(c.id)) ?? [])
  const activeProfile = computed(() => props.profiles.find(p => p.id === profileId.value))
  const activeJudge = computed(() => props.profiles.find(p => p.id === judgeProfile.value))
  const activeProtocol = computed(() => activeProfile.value?.protocol ?? 'chat')

  // 仅首次新建可默认首个连接。被删除的连接保持原引用，不能悄悄换账户。
  watch(() => props.profiles[0]?.id, id => {
    if (id && !profileId.value) profileId.value = id
  }, { immediate: true })
  watch(profileId, () => {
    selectedModels.value = []; modelSearch.value = ''; reasoningEfforts.value = Object.create(null)
  }, { flush: 'sync' })
  watch(judgeProfile, () => { judgeModel.value = '' }, { flush: 'sync' })

  // 同一连接作裁判和被测方时，共用一次手动刷新。父组件重载连接后，以新的缓存为准。
  const refreshes = reactive(new Set<string>())
  const refreshErrors = reactive(new Map<string, string>())
  const caches = shallowRef(new Map<string, ModelCache>())
  let disposed = false
  watch(() => props.profiles, () => { caches.value = new Map(); refreshErrors.clear() })
  function cache(profile?: Profile) { return profile && (caches.value.get(connectionKey(profile)) ?? profile.model_cache) }
  const modelCache = computed(() => cache(activeProfile.value))
  const judgeCache = computed(() => cache(activeJudge.value))
  const models = computed(() => modelCache.value?.models ?? [])
  const judgeModels = computed(() => judgeCache.value?.models ?? [])
  const filteredModels = computed(() => {
    const query = modelSearch.value.trim().toLowerCase()
    return query ? models.value.filter(id => id.toLowerCase().includes(query)) : models.value
  })
  const modelLoading = computed(() => refreshes.has(profileId.value))
  const judgeLoading = computed(() => refreshes.has(judgeProfile.value))
  const modelError = computed(() => refreshErrors.get(connectionKey(activeProfile.value)) ?? '')
  const judgeError = computed(() => refreshErrors.get(connectionKey(activeJudge.value)) ?? '')
  async function fetchModels(judge = false) {
    const profile = judge ? activeJudge.value : activeProfile.value
    if (!profile || refreshes.has(profile.id)) return
    const id = profile.id
    const key = connectionKey(profile)
    const current = () => !disposed && key === connectionKey(props.profiles.find(p => p.id === id))
    refreshes.add(id); refreshErrors.delete(key)
    try {
      const data = await api.refreshModels(id, profile.connection_version)
      if (!current()) return
      caches.value = new Map(caches.value).set(key, {
        models: [...new Set(data.models.map(m => m.id))], fetched_at: data.fetched_at ?? '',
      })
      events.modelsChanged()
    } catch (e) {
      if (current()) refreshErrors.set(key, (cache(profile) ? '刷新失败，仍显示上次获取的列表：' : '') + errorMessage(e))
    } finally { refreshes.delete(id) }
  }

  // 未列出的 ID 仍是普通选项，核对状态仅在当前草稿内存中，主模型与裁判分开授权。
  const manualModel = ref('')
  const manualJudge = ref('')
  const checkedModels = ref<string[]>([])
  const checkedJudge = ref(false)
  const unlistedModels = computed(() => selectedModels.value.filter(id => !models.value.includes(id)))
  const unlistedJudge = computed(() => judgeEnabled.value && !!judgeModel.value && !judgeModels.value.includes(judgeModel.value))
  function clearModelsCheck() { manualModel.value = ''; checkedModels.value = [] }
  function clearJudgeCheck() { manualJudge.value = ''; checkedJudge.value = false }
  function resetChecks() { clearModelsCheck(); clearJudgeCheck() }
  watch(() => connectionKey(activeProfile.value), clearModelsCheck, { flush: 'sync' })
  watch([() => connectionKey(activeJudge.value), judgeEnabled, judgeModel], clearJudgeCheck, { flush: 'sync' })
  watch([source, () => props.active], resetChecks, { flush: 'sync' })
  // 撤选或重新进入缓存后不能沿用核对结果，哪怕稍后又出现相同的 ID。
  watch(unlistedModels, ids => {
    checkedModels.value = checkedModels.value.filter(id => ids.includes(id))
  }, { flush: 'sync' })
  watch(unlistedJudge, () => { checkedJudge.value = false }, { flush: 'sync' })

  function entryIssue(input: string, judge: boolean) {
    const id = input.trim()
    if (!validModelId(id)) return '模型 ID 需为 1–200 个字符，不能是空白或含控制字符。'
    if (judge ? judgeModel.value === id : selectedModels.value.includes(id)) return '已选择这个模型。'
    if ((judge ? judgeModels : models).value.includes(id)) return '列表中已有这个模型，请直接选择。'
    if (!judge && selectedModels.value.length >= MAX_MODELS) return `最多选择 ${MAX_MODELS} 个模型。`
    return ''
  }
  const manualModelIssue = computed(() => entryIssue(manualModel.value, false))
  const manualJudgeIssue = computed(() => entryIssue(manualJudge.value, true))
  function addManualModel(judge = false) {
    if (source.value || props.active === false) return
    if (judge) {
      if (!judgeEnabled.value || !activeJudge.value || judgeLoading.value || manualJudgeIssue.value) return
      judgeModel.value = manualJudge.value.trim()
    } else {
      if (!activeProfile.value || modelLoading.value || manualModelIssue.value) return
      selectedModels.value = [...selectedModels.value, manualModel.value.trim()]
      manualModel.value = ''
    }
  }

  function restore(config: RunConfig, retest: RetestDraft | null) {
    invalidatePreview()
    resetChecks()
    const clean = presetConfig(config)
    source.value = retest
    profileId.value = clean.profile_id
    selectedModels.value = clean.models
    modelSearch.value = ''
    reasoningEfforts.value = clean.reasoning_effort ?? Object.create(null)
    caseIds.value = clean.case_ids
    repeats.value = retest ? 1 : clean.repeats
    concurrency.value = clean.concurrency
    maxOutput.value = clean.max_output_tokens
    contextSize.value = clean.context_size
    // 重测和套用旧方案都不自动提额。仅新建或未选鹈鹕的草稿采用新默认值。
    pelicanLimit.value = clean.case_output_limits?.[PELICAN] ?? NEW_LIMIT
    watermarkMode.value = retest && hasPelican.value && config.watermark?.mode === 'custom' ? 'custom' : 'random'
    watermarkValue.value = watermarkMode.value === 'custom' ? config.watermark?.value ?? '' : ''
    const judge = retest ? undefined : clean.judge
    judgeEnabled.value = !!judge
    judgeProfile.value = judge?.profile_id ?? ''
    judgeModel.value = judge?.model ?? ''
  }
  function applyPreset(preset: TestPreset) { restore(preset.config, null) }
  const oldLimit = computed(() => {
    const original = source.value?.config
    if (!original) return null
    return original.case_ids.includes(PELICAN) ? original.case_output_limits?.[PELICAN] ?? LEGACY_LIMIT : source.value?.outputLimit ?? null
  })

  const effectiveConfig = computed<RunConfig>(() => {
    const config = presetConfig({
      profile_id: profileId.value, models: selectedModels.value, case_ids: caseIds.value, repeats: repeats.value,
      max_output_tokens: Number(maxOutput.value), concurrency: concurrency.value, context_size: contextSize.value,
      case_output_limits: { [PELICAN]: pelicanLimit.value }, reasoning_effort: reasoningEfforts.value,
      judge: judgeEnabled.value ? { profile_id: judgeProfile.value, model: judgeModel.value } : undefined,
    })
    if (hasPelican.value) {
      config.watermark = { mode: watermarkMode.value, value: watermarkMode.value === 'custom' ? watermarkValue.value.trim() : '' }
    }
    if (source.value) {
      config.source_run_id = source.value.runId
      config.source_result_id = source.value.resultId
    }
    return config
  })

  // 保留所有失效引用。手动核对只解除本次测试的列表限制，不豁免其他校验。
  const missingCases = computed(() => props.catalog ? caseIds.value.filter(id => !props.catalog?.cases.some(c => c.id === id)) : [])
  const issues = computed(() => {
    const errors: string[] = []
    if (profileId.value && !activeProfile.value) errors.push(`测试连接已失效：${profileId.value}`)
    for (const model of selectedModels.value) {
      if (!validModelId(model)) errors.push(`模型 ID 无效（须为 1–200 个字符，不能全为空白或含控制字符）：${model}`)
      else if (unlistedModels.value.includes(model) && !checkedModels.value.includes(model)) errors.push(`请核对列表外的模型 ID：${model}`)
      const level = reasoningEfforts.value[model]
      if (level && effortLevels.value && !effortChoices(model, activeProtocol.value, effortLevels.value).options.includes(level)) {
        errors.push(`${model} 的推理档位 ${level} 当前不可选，请重新选择。`)
      }
    }
    for (const id of missingCases.value) errors.push(`题目已失效：${id}`)
    if (judgeEnabled.value) {
      if (judgeProfile.value && !activeJudge.value) errors.push(`裁判连接已失效：${judgeProfile.value}`)
      if (judgeModel.value && !validModelId(judgeModel.value)) errors.push(`裁判模型 ID 无效：${judgeModel.value}`)
      else if (unlistedJudge.value && !checkedJudge.value) errors.push(`请重新核对裁判模型：${judgeModel.value}`)
    }
    return errors
  })
  const disabledReason = computed(() => {
    const c = effectiveConfig.value
    if (props.active === false) return '请返回开始页'
    if (!props.catalog) return '请先加载测试目录'
    if (modelLoading.value || (judgeEnabled.value && judgeLoading.value)) return '正在刷新模型列表'
    if (issues.value.length) return `请核对 ${issues.value.length} 项配置`
    if (!activeProfile.value) return '请先添加或选择连接'
    if (!c.models.length) return '请选择至少一个模型'
    if (c.models.length > MAX_MODELS) return `最多选择 ${MAX_MODELS} 个模型`
    if (new Set(c.models).size !== c.models.length) return '不能重复选择模型'
    if (!c.case_ids.length) return '请选择至少一道题'
    if (c.case_ids.length > 40) return '最多选择 40 道题'
    if (source.value) {
      const original = source.value.config
      const model = original.models[0]
      const efforts = original.reasoning_effort
      const originalLevel = efforts && Object.hasOwn(efforts, model) ? efforts[model] : undefined
      if (c.profile_id !== original.profile_id || c.models.length !== 1 || c.models[0] !== model ||
          c.case_ids.length !== 1 || c.case_ids[0] !== original.case_ids[0] || c.repeats !== 1 || c.judge ||
          c.reasoning_effort?.[model] !== originalLevel) {
        return '单题重测仅限原连接、模型、档位和题目一次；请转为普通测试后再调整'
      }
    }
    if (!Number.isInteger(c.max_output_tokens) || c.max_output_tokens < 128 || c.max_output_tokens > 8192) return '通用上限应为 128–8,192 的整数'
    if (hasPelican.value && !PELICAN_LIMITS.some(n => n === pelicanLimit.value)) return '请选择有效的鹈鹕输出上限'
    if (c.watermark?.mode === 'custom' && !/^[A-Za-z0-9]{3,16}$/.test(c.watermark.value)) return '校验码须为 3–16 位字母或数字'
    if (c.judge && (!activeJudge.value || !c.judge.model)) return '请选择裁判连接和模型'
    return ''
  })
  const presetDisabledReason = computed(() => disabledReason.value || (unlistedModels.value.length || unlistedJudge.value
    ? '手动核对的模型仅限本次测试，不能保存为方案' : ''))

  const busy = ref(false)
  const starting = ref(false)
  const error = ref('')
  const needsRefresh = ref(false)
  const preview = shallowRef<Preview | null>(null)
  const pending = shallowRef<RunConfig | null>(null)
  const confirmed = ref(false)
  const canPreview = computed(() => !disabledReason.value && !busy.value && !starting.value && !preview.value)
  let sequence = 0
  let requestId = ''
  function invalidatePreview() {
    sequence++
    requestId = ''; error.value = ''; busy.value = false; needsRefresh.value = false
    pending.value = null; preview.value = null; confirmed.value = false
  }
  function checkConnections(data: Preview, config: RunConfig) {
    const mainMatches = data.profile?.id === config.profile_id && connectionKey(data.profile) === connectionKey(activeProfile.value)
    const judgeMatches = config.judge
      ? data.judge_profile?.id === config.judge.profile_id && connectionKey(data.judge_profile) === connectionKey(activeJudge.value)
      : data.judge_profile == null
    if (mainMatches && judgeMatches) return true
    invalidatePreview()
    resetChecks()
    error.value = `${mainMatches ? '裁判' : '测试'}连接信息缺失或与服务端不一致，请刷新连接，重新核对后再预览。`
    needsRefresh.value = true
    return false
  }
  // 搜索词、未选模型的档位、随机模式下的输入不会作废预览。
  watch(() => JSON.stringify([
    effectiveConfig.value, connectionKey(activeProfile.value), judgeEnabled.value && connectionKey(activeJudge.value),
    props.catalog?.version, selectedCases.value, disabledReason.value,
  ]), invalidatePreview, { flush: 'sync' })
  async function showPreview() {
    if (!canPreview.value) return
    invalidatePreview()
    const current = sequence
    const config = effectiveConfig.value
    busy.value = true
    try {
      const data = await api.preview(config)
      if (current !== sequence || !checkConnections(data, config)) return
      if (!data.revision?.trim()) throw new Error('预览缺少有效修订号，请重新预览。')
      if ((data.worst_requests ?? data.requests) > 240) throw new Error('本轮最多允许 240 次请求，请减少模型、题目或重复次数。')
      requestId = newRequestId()
      pending.value = config; preview.value = data
    } catch (e) {
      if (current === sequence) error.value = errorMessage(e)
    } finally { if (current === sequence) busy.value = false }
  }
  async function start() {
    const config = pending.value
    const data = preview.value
    if (!config || !data?.revision || !requestId || !confirmed.value || starting.value || disabledReason.value) return
    if (!checkConnections(data, config)) return
    const current = sequence
    starting.value = true; error.value = ''
    try {
      const run = await api.createRun(config, data.revision, requestId)
      if (current !== sequence) return
      invalidatePreview()
      resetChecks()
      // 开始页在其他页面下保持挂载。完成一次提交后，不把旧报告关联带入下次新建。
      source.value = null
      events.started(run.id)
    } catch (e) {
      if (current !== sequence) return
      if (e && typeof e === 'object' && 'status' in e && e.status === 409) {
        invalidatePreview()
        error.value = `${errorMessage(e)} 请重新预览后再确认。`
      } else {
        // 网络异常时保留同一确认的幂等键，避免一次确认产生两份收费任务。
        error.value = errorMessage(e)
      }
    } finally { starting.value = false }
  }

  watch(() => props.retestDraft, draft => {
    if (!draft) return
    restore(draft.config, draft)
    events.draftConsumed()
  }, { immediate: true })
  async function loadEfforts() {
    effortError.value = ''
    try {
      const levels = await api.effortLevels()
      if (!disposed) effortLevels.value = levels
    } catch (e) { if (!disposed) effortError.value = '推理档位参考加载失败：' + errorMessage(e) }
  }
  onMounted(loadEfforts)
  onScopeDispose(() => { disposed = true; sequence++; requestId = '' })

  return {
    profileId, activeProfile, activeProtocol, models, modelCache, modelLoading, modelError, modelSearch, filteredModels, selectedModels, fetchModels,
    caseIds, selectedCases, hasPelican, missingCases, repeats, maxOutput, pelicanLimit, concurrency, contextSize,
    reasoningEfforts, effortLevels, effortError, loadEfforts, watermarkMode, watermarkValue,
    judgeEnabled, judgeProfile, activeJudge, judgeModel, judgeModels, judgeCache, judgeLoading, judgeError,
    manualModel, manualJudge, manualModelIssue, manualJudgeIssue, addManualModel, unlistedModels, unlistedJudge, checkedModels, checkedJudge,
    issues, disabledReason, presetDisabledReason, needsRefresh, source, oldLimit, effectiveConfig, applyPreset,
    busy, starting, error, preview, pending, confirmed, canPreview, showPreview, start, invalidatePreview,
  }
}

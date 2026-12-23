<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, ChevronDown, CircleHelp, Clock3, FlaskConical, Gauge, Info, KeyRound, Layers3, LoaderCircle, PencilLine, Plus, Search, ShieldCheck, Sparkles, Wallet } from 'lucide-vue-next'
import type { Catalog, EffortLevels, Model, Preview, Profile, RunConfig } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, number } from '../utils'
import CaseEditor from './CaseEditor.vue'
import EffortSelect from './EffortSelect.vue'
import ModalDialog from './ModalDialog.vue'
const props = defineProps<{ profiles: Profile[]; catalog: Catalog | null; loading: boolean }>()
const emit = defineEmits<{ manageKeys: []; started: [id: string]; retry: []; catalogChanged: []; modelsChanged: []; notify: [message: string] }>()
const editingCase = ref('')
const timeoutCase = ref<{ id: string; title: string; defaultMinutes: number } | null>(null)
const timeoutMinutes = ref<number | ''>('')
const timeoutBusy = ref(false)
const timeoutError = ref('')
function openTimeout(test: { id: string; title: string; displayName?: string; timeout_seconds?: number; default_timeout_seconds?: number }) {
  const current = Math.round((test.timeout_seconds ?? 0) / 60)
  timeoutMinutes.value = current
  timeoutCase.value = { id: test.id, title: test.displayName ?? test.title, defaultMinutes: Math.round((test.default_timeout_seconds ?? test.timeout_seconds ?? 0) / 60) }
  timeoutError.value = ''
}
async function saveTimeout(reset = false) {
  const item = timeoutCase.value
  if (!item || timeoutBusy.value) return
  // 输入框清空时是空字符串，按无效处理（NaN 通不过整数检查）
  const minutes: number | null = reset ? null : typeof timeoutMinutes.value === 'number' ? timeoutMinutes.value : NaN
  if (minutes !== null && (!Number.isInteger(minutes) || minutes < 1 || minutes > 120)) { timeoutError.value = '请输入 1 到 120 之间的整数分钟。'; return }
  timeoutBusy.value = true; timeoutError.value = ''
  try {
    const saved = await api.setCaseTimeout(item.id, minutes)
    timeoutCase.value = null
    caseSaved(saved.timeout_edited ? `已把「${item.title}」的最长等待改为 ${Math.round(saved.timeout_seconds / 60)} 分钟。` : `「${item.title}」已恢复默认等待时间。`)
  } catch (e) { timeoutError.value = errorMessage(e) }
  finally { timeoutBusy.value = false }
}
function caseSaved(message: string) { emit('notify', message); emit('catalogChanged') }
const profileId = ref('')
const models = ref<Model[]>([])
const selectedModels = ref<string[]>([])
const modelSearch = ref('')
const modelLoading = ref(false)
const modelLoaded = ref(false)
const modelError = ref('')
const modelFetchedAt = ref('')
const caseIds = ref<string[]>([])
const repeats = ref(1)
const maxOutput = ref(2048)
const concurrency = ref(1)
const contextSize = ref<4096 | 8192>(4096)
const reasoningEfforts = ref<Record<string, string>>(Object.create(null))
const effortLevels = ref<EffortLevels | null>(null)
const watermarkMode = ref<'random' | 'custom'>('random')
const watermarkValue = ref('')
const judgeEnabled = ref(false)
const judgeProfile = ref('')
const judgeModel = ref('')
const judgeModels = ref<Model[]>([])
const judgeLoading = ref(false)
const judgeLoaded = ref(false)
const judgeError = ref('')
const judgeFetchedAt = ref('')
const busy = ref(false)
const starting = ref(false)
const error = ref('')
const preview = ref<Preview | null>(null)
const pending = ref<RunConfig | null>(null)
const confirmed = ref(false)
const commonDefinitions = [
  { id: 'svg.pelican', name: '鹈鹕动画' },
  { id: 'fingerprint.modeltrace', name: '模型指纹' },
  { id: 'ability.candy', name: '经典糖果' },
  { id: 'compatibility.degrade', name: 'gpt-6.3-astra专用检测' },
]
const commonIds = new Set(commonDefinitions.map(item => item.id))
const commonCases = computed(() => commonDefinitions.flatMap(item => {
  const test = props.catalog?.cases.find(test => test.id === item.id)
  return test ? [{ ...test, displayName: test.title_edited ? test.title : item.name }] : []
}))
const otherModules = computed(() => props.catalog?.modules.filter(module => moduleCases(module.id).length > 0) || [])
let modelGeneration = 0
let judgeGeneration = 0
let catalogInitialized = false
watch(() => props.profiles, profiles => {
  if (!profiles.some(p => p.id === profileId.value)) profileId.value = profiles[0]?.id || ''
  if (!profiles.some(p => p.id === judgeProfile.value)) judgeProfile.value = ''
}, { immediate: true })
// 模型列表按密钥缓存在本地：切换密钥时直接展示上次获取的列表，只有点击「重新获取」才发起请求。
function cachedModels(profile: Profile | undefined): Model[] {
  return (profile?.model_cache?.models ?? []).map(id => ({ id }))
}
watch(() => props.profiles.find(p => p.id === profileId.value), (profile, previous) => {
  const switched = previous?.id !== profile?.id
  // 只有真正切换密钥才作废旧请求；刷新缓存后 profiles 被替换不应打断进行中的获取。
  if (switched) {
    modelGeneration++; selectedModels.value = []; modelSearch.value = ''; modelLoading.value = false
    reasoningEfforts.value = Object.create(null)
  }
  const list = cachedModels(profile)
  if (profile?.model_cache) {
    models.value = list; modelLoaded.value = true; modelFetchedAt.value = profile.model_cache.fetched_at
    selectedModels.value = selectedModels.value.filter(id => list.some(m => m.id === id))
  } else { models.value = []; modelLoaded.value = false; modelFetchedAt.value = ''; selectedModels.value = [] }
  modelError.value = ''; preview.value = null; pending.value = null
}, { immediate: true })
watch(() => props.profiles.find(p => p.id === judgeProfile.value), (profile, previous) => {
  const switched = previous?.id !== profile?.id
  if (switched) { judgeGeneration++; judgeModel.value = ''; judgeLoading.value = false }
  const list = cachedModels(profile)
  if (profile?.model_cache) {
    judgeModels.value = list; judgeLoaded.value = true; judgeFetchedAt.value = profile.model_cache.fetched_at
    if (!list.some(m => m.id === judgeModel.value)) judgeModel.value = ''
  } else { judgeModels.value = []; judgeLoaded.value = false; judgeFetchedAt.value = ''; judgeModel.value = '' }
  judgeError.value = ''; preview.value = null; pending.value = null
}, { immediate: true })
watch(() => props.catalog, catalog => {
  if (!catalog) return
  caseIds.value = catalogInitialized ? caseIds.value.filter(id => catalog.cases.some(c => c.id === id)) : []
  catalogInitialized = true
}, { immediate: true })
const activeProtocol = computed(() => props.profiles.find(p => p.id === profileId.value)?.protocol ?? 'chat')
watch(activeProtocol, protocol => {
  if (protocol !== 'messages') return
  for (const [model, level] of Object.entries(reasoningEfforts.value)) {
    // 档位参考尚未加载或请求失败时保留用户的选择，交由选择框本身与后端校验处理。
    if (effortLevels.value && !effortLevels.value.messages.includes(level)) delete reasoningEfforts.value[model]
  }
})
const filteredModels = computed(() => models.value.filter(m => m.id.toLowerCase().includes(modelSearch.value.trim().toLowerCase())))
const selectedCases = computed(() => props.catalog?.cases.filter(c => caseIds.value.includes(c.id)) || [])
const selectedModules = computed(() => new Set(selectedCases.value.map(c => c.module)).size)
const plannedTests = computed(() => selectedModels.value.length * caseIds.value.length * repeats.value)
const canPreview = computed(() => !busy.value && !starting.value && !!props.catalog && !!profileId.value && selectedModels.value.length > 0 && caseIds.value.length > 0 && Number.isInteger(maxOutput.value) && maxOutput.value >= 128 && maxOutput.value <= 8192 && (!judgeEnabled.value || (!!judgeProfile.value && !!judgeModel.value)))
const profileName = (id: string) => props.profiles.find(p => p.id === id)?.name || '已移除的密钥'
const moduleCases = (id: string) => props.catalog?.cases.filter(c => c.module === id && !commonIds.has(c.id)) || []
const moduleSelected = (id: string) => moduleCases(id).filter(c => caseIds.value.includes(c.id)).length
function toggleModule(id: string) {
  const ids = moduleCases(id).map(c => c.id)
  caseIds.value = ids.every(id => caseIds.value.includes(id)) ? caseIds.value.filter(id => !ids.includes(id)) : [...new Set([...caseIds.value, ...ids])]
}
async function fetchModels(judge = false) {
  const id = judge ? judgeProfile.value : profileId.value
  if (!id) return
  const generation = judge ? ++judgeGeneration : ++modelGeneration
  if (judge) { judgeLoading.value = true; judgeError.value = '' } else { modelLoading.value = true; modelError.value = '' }
  try {
    const response = await api.refreshModels(id)
    if (generation !== (judge ? judgeGeneration : modelGeneration)) return
    const list = [...new Map(response.models.map(model => [model.id, model])).values()]
    if (judge) { judgeModels.value = list; judgeLoaded.value = true; judgeFetchedAt.value = response.fetched_at ?? ''; if (!list.some(m => m.id === judgeModel.value)) judgeModel.value = '' }
    else { models.value = list; modelLoaded.value = true; modelFetchedAt.value = response.fetched_at ?? ''; selectedModels.value = selectedModels.value.filter(id => list.some(m => m.id === id)) }
    emit('modelsChanged')
  } catch (e) {
    if (generation !== (judge ? judgeGeneration : modelGeneration)) return
    if (judge) judgeError.value = (judgeLoaded.value ? '刷新失败，仍显示上次获取的列表：' : '') + errorMessage(e)
    else modelError.value = (modelLoaded.value ? '刷新失败，仍显示上次获取的列表：' : '') + errorMessage(e)
  } finally {
    if (generation === (judge ? judgeGeneration : modelGeneration)) { if (judge) judgeLoading.value = false; else modelLoading.value = false }
  }
}
const effectiveConfig = computed<RunConfig>(() => {
  const config: RunConfig = { profile_id: profileId.value, models: [...selectedModels.value], case_ids: [...caseIds.value], repeats: repeats.value, max_output_tokens: maxOutput.value, concurrency: concurrency.value, context_size: contextSize.value }
  if (judgeEnabled.value) config.judge = { profile_id: judgeProfile.value, model: judgeModel.value }
  const efforts: Record<string, string> = Object.create(null)
  for (const model of selectedModels.value) { const level = reasoningEfforts.value[model]; if (level) efforts[model] = level }
  if (Object.keys(efforts).length) config.reasoning_effort = efforts
  if (caseIds.value.includes('svg.pelican')) config.watermark = { mode: watermarkMode.value, value: watermarkMode.value === 'custom' ? watermarkValue.value.trim() : '' }
  return config
})
let previewRevision = 0
let previewRequest = 0
watch(() => JSON.stringify([
  effectiveConfig.value,
  props.profiles.find(p => p.id === profileId.value)?.base_url, activeProtocol.value,
  judgeEnabled.value ? props.profiles.find(p => p.id === judgeProfile.value) : null,
  props.catalog?.version,
]), () => {
  previewRevision++; previewRequest++
  preview.value = null; pending.value = null; confirmed.value = false; busy.value = false; error.value = ''
}, { flush: 'sync' })

async function showPreview() {
  if (!canPreview.value) return
  busy.value = true; error.value = ''; confirmed.value = false
  const config = effectiveConfig.value
  const revision = previewRevision
  const request = ++previewRequest
  const generation = modelGeneration
  const judgeRequestGeneration = judgeGeneration
  const current = () => request === previewRequest && revision === previewRevision
    && generation === modelGeneration && judgeRequestGeneration === judgeGeneration
  try {
    const data = await api.preview(config)
    if (!current()) return
    pending.value = config; preview.value = data
  }
  catch (e) { if (current()) error.value = errorMessage(e) }
  finally { if (request === previewRequest) busy.value = false }
}
async function start() {
  if (!pending.value || !confirmed.value || starting.value) return
  starting.value = true; error.value = ''
  try { const run = await api.createRun(pending.value); preview.value = null; pending.value = null; emit('started', run.id) }
  catch (e) { error.value = errorMessage(e) }
  finally { starting.value = false }
}
onMounted(async () => { try { effortLevels.value = await api.effortLevels() } catch { /* 档位参考加载失败不影响测试 */ } })

</script>

<template>
  <section class="view">
    <header class="page-heading"><div><h1>新建测试</h1><p>选择测试和模型，确认调用规模后开始。</p></div></header>
    <section v-if="catalog && commonCases.length" class="panel common-tests" aria-labelledby="common-tests-title">
      <div class="panel-heading"><h2 id="common-tests-title">常用测试</h2><div class="button-row"><button class="text-button" @click="caseIds = commonCases.map(test => test.id)">仅选常用项</button><button class="text-button muted" :disabled="!caseIds.length" @click="caseIds = []">清空</button></div></div>
      <div class="common-grid">
        <label v-for="test in commonCases" :key="test.id" class="common-test case-option" :class="{ selected: caseIds.includes(test.id) }">
          <input v-model="caseIds" type="checkbox" :value="test.id" />
          <span><span class="common-title">{{ test.displayName }}</span><span v-if="test.description && test.description !== test.displayName && test.description !== test.title" class="case-description">{{ test.description }}</span><span v-if="test.manual || test.requires_vision || test.timeout_seconds || test.editable" class="common-tags"><span v-if="test.edited" class="micro-tag edited-tag">已修改</span><button v-if="test.editable" type="button" class="micro-tag edit-tag" @click.prevent.stop="editingCase = test.id"><PencilLine :size="11" />编辑题目</button><span v-if="test.manual" class="micro-tag">人工评审</span><span v-if="test.requires_vision" class="micro-tag">需要视觉</span><button v-if="test.timeout_seconds" type="button" class="micro-tag edit-tag" :class="{ 'edited-tag': test.timeout_edited }" :title="`单次请求最长等待时间，点击修改${test.timeout_edited ? `（默认 ${Math.round((test.default_timeout_seconds ?? 0) / 60)} 分钟）` : ''}`" @click.prevent.stop="openTimeout(test)"><Clock3 :size="11" />最长等 {{ Math.round(test.timeout_seconds / 60) }} 分钟</button></span></span>
        </label>
      </div>
    </section>
    <div class="builder-layout">
      <div class="builder-sections">
        <section class="panel">
          <div class="step-heading"><span class="step-number">01</span><div><h2>连接与模型</h2><p>选择一把密钥，获取它可以调用的模型。</p></div><button class="text-button push-right" @click="emit('manageKeys')"><Plus :size="15" />管理密钥</button></div>
          <div class="section-body">
            <div v-if="!profiles.length" class="inline-empty"><KeyRound :size="24" /><div><strong>还没有可用的 API 密钥</strong><p>手动添加后即可获取模型，不需要登录任何平台。</p></div><button class="button" @click="emit('manageKeys')">添加密钥<ArrowRight :size="15" /></button></div>
            <template v-else>
              <label for="run-profile">测试使用的密钥</label>
              <div class="input-action"><select id="run-profile" v-model="profileId"><option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }} · {{ profile.protocol }}</option></select><button class="button" :disabled="modelLoading || !profileId" @click="fetchModels()"><LoaderCircle v-if="modelLoading" :size="16" class="spin" /><Layers3 v-else :size="16" />{{ modelLoading ? '获取中' : modelLoaded ? '重新获取' : '获取模型' }}</button></div>
              <div v-if="modelError" class="alert error" role="alert">{{ modelError }}</div>
              <div v-if="!modelLoaded && !modelLoading" class="model-placeholder"><Layers3 :size="20" /><span>点击「获取模型」，选择本次参与测试的模型。</span></div>
              <div v-if="modelLoaded" class="model-picker">
                <p v-if="modelFetchedAt" class="small muted model-fetched">上次获取：{{ dateTime(modelFetchedAt) }} · 已保存在本机</p>
                <div class="filter-bar"><div class="search-input"><Search :size="16" /><input v-model="modelSearch" aria-label="搜索可用模型" placeholder="搜索模型名称…" /></div><span class="small muted">已选 <strong>{{ selectedModels.length }}</strong> / {{ models.length }}</span></div>
                <div class="selection-actions"><button class="text-button" :disabled="!filteredModels.length" @click="selectedModels = [...new Set([...selectedModels, ...filteredModels.map(m => m.id)])]">选择搜索结果</button><span>·</span><button class="text-button muted" :disabled="!selectedModels.length" @click="selectedModels = []">清空选择</button></div>
                <div class="model-options"><label v-for="model in filteredModels" :key="model.id" class="model-option" :class="{ selected: selectedModels.includes(model.id) }"><input v-model="selectedModels" type="checkbox" :value="model.id" /><span class="mono">{{ model.id }}</span><Check v-if="selectedModels.includes(model.id)" :size="15" class="selected-check" /></label></div>
                <p v-if="!filteredModels.length" class="empty-line">{{ models.length ? '没有匹配的模型，试试其他关键词。' : '服务未返回可用模型，请检查密钥权限与协议。' }}</p>
                <div v-if="selectedModels.length" class="effort-picker">
                  <p class="small muted">推理档位（可选）— 不同模型支持的等级不同，默认不传该参数</p>
                  <EffortSelect v-for="model in selectedModels" :key="model" v-model="reasoningEfforts[model]"
                    :model="model" :protocol="activeProtocol" :levels="effortLevels" />
                </div>
              </div>
            </template>
          </div>
        </section>
        <details class="panel advanced-run">
          <summary class="step-heading"><span class="step-number">02</span><div><h2>其他测试</h2><p>按需展开分类，常用测试已置顶。</p></div><span class="badge neutral push-right">共选 {{ caseIds.length }} 项</span><ChevronDown class="section-chevron muted" :size="18" /></summary>
          <div class="section-body">
            <div v-if="loading && !catalog" class="loading-line"><LoaderCircle class="spin" :size="19" />正在加载测试目录…</div>
            <div v-else-if="!catalog" class="inline-empty"><Info :size="22" /><div><strong>测试目录暂不可用</strong><p>请确认本地服务已启动。</p></div><button class="button" @click="emit('retry')">重新加载</button></div>
            <template v-else>
              <div class="selection-actions catalog-actions"><span>{{ otherModules.length }} 个分类 · {{ otherModules.reduce((total, module) => total + moduleCases(module.id).length, 0) }} 项</span><button class="text-button muted push-right" :disabled="!caseIds.length" @click="caseIds = []">清空选择</button></div>
              <div class="module-grid"><details v-for="module in otherModules" :key="module.id" class="module-card"><summary><input type="checkbox" :aria-label="`选择其他测试中的${module.name}全部项目`" :checked="moduleSelected(module.id) === moduleCases(module.id).length" :indeterminate="moduleSelected(module.id) > 0 && moduleSelected(module.id) < moduleCases(module.id).length" @click.stop @change="toggleModule(module.id)" /><span>{{ module.name }}</span><span class="module-count">{{ moduleSelected(module.id) }}/{{ moduleCases(module.id).length }}</span><ChevronDown :size="14" /></summary><p v-if="module.description !== module.name" class="module-description">{{ module.description }}</p><div class="case-list"><label v-for="test in moduleCases(module.id)" :key="test.id" class="case-option"><input v-model="caseIds" type="checkbox" :value="test.id" /><span><span class="case-title">{{ test.title }}<span v-if="test.manual" class="micro-tag">人工</span><span v-if="test.requires_vision" class="micro-tag">视觉</span><span v-if="test.edited" class="micro-tag edited-tag">已修改</span><button v-if="test.editable" type="button" class="micro-tag edit-tag" :aria-label="`编辑题目：${test.title}`" @click.prevent.stop="editingCase = test.id"><PencilLine :size="11" />编辑</button><button v-if="test.timeout_seconds" type="button" class="micro-tag edit-tag" :class="{ 'edited-tag': test.timeout_edited }" title="单次请求最长等待时间，点击修改" @click.prevent.stop="openTimeout(test)"><Clock3 :size="11" />最长等 {{ Math.round(test.timeout_seconds / 60) }} 分钟</button></span><span v-if="test.description && test.description !== test.title" class="case-description">{{ test.description }}</span></span></label></div></details></div>
              <p v-if="!otherModules.length" class="small muted">暂无其他测试。</p>
              <p class="field-hint footnote"><CircleHelp :size="14" />N/A 表示接口或模型不支持该项测试。</p>
            </template>
          </div>
        </details>
        <details class="panel advanced-run">
          <summary class="step-heading"><span class="step-number">03</span><div><h2>高级运行参数</h2><p>重复 {{ repeats }} 次 · 并发 {{ concurrency }} · 裁判{{ judgeEnabled ? '开启（额外费用）' : '关闭' }}</p></div><ChevronDown class="muted push-right" :size="18" /></summary>
          <div class="section-body">
            <div class="parameters-grid"><div><label for="repeats">每题重复</label><select id="repeats" v-model.number="repeats"><option :value="1">1 次 · 快速检查</option><option :value="2">2 次 · 观察波动</option><option :value="3">3 次 · 稳定性对照</option></select></div><div><label for="concurrency">并发请求</label><select id="concurrency" v-model.number="concurrency"><option :value="1">1 · 串行</option><option :value="2">2 · 标准</option><option :value="3">3 · 并行</option></select></div><div><label for="max-output">单次最大输出 token</label><input id="max-output" v-model.number="maxOutput" type="number" min="128" max="8192" step="1" required /><p class="field-hint">128–8,192；较小上限可能截断回答。</p></div><div><label for="context-size">长上下文测试规模</label><select id="context-size" v-model.number="contextSize"><option :value="4096">4,096 tokens</option><option :value="8192">8,192 tokens</option></select><p class="field-hint">不是服务商模型的上下文窗口声明。</p></div></div>
            <div v-if="caseIds.includes('svg.pelican')" class="parameters-grid watermark-grid"><div><label for="watermark-mode">鹈鹕校验码水印</label><select id="watermark-mode" v-model="watermarkMode"><option value="random">每次随机生成</option><option value="custom">自定义校验码</option></select></div><div v-if="watermarkMode === 'custom'"><label for="watermark-value">自定义校验码</label><input id="watermark-value" v-model="watermarkValue" maxlength="16" placeholder="3–16 位字母或数字" aria-label="自定义校验码" /></div><p class="field-hint">要求模型在画面右下角显示校验码。报告只检查静态文字，实际显示位置和动态绘制效果请看预览。</p></div>
            <div class="judge-section"><label class="switch-label" for="judge-enabled"><span><strong><Sparkles :size="16" />启用模型裁判</strong><span class="field-hint">可选 · 仅用于静态 SVG 作品；HTML 动画始终人工评审。默认关闭。</span></span><input id="judge-enabled" v-model="judgeEnabled" type="checkbox" role="switch" class="switch" /></label><div v-if="judgeEnabled" class="judge-fields"><div class="alert warning"><Wallet :size="17" /><span>静态 SVG 作品与对应题面会发送给裁判，产生额外调用与费用；HTML 动画不发送给裁判，只能人工评分。你可以使用独立密钥，不会自动获取其他密钥的模型。</span></div><label for="judge-profile">裁判使用的密钥</label><div class="input-action"><select id="judge-profile" v-model="judgeProfile"><option value="">选择一把密钥</option><option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }} · {{ profile.protocol }}</option></select><button class="button" :disabled="!judgeProfile || judgeLoading" @click="fetchModels(true)"><LoaderCircle v-if="judgeLoading" :size="15" class="spin" />{{ judgeLoading ? '获取中' : judgeLoaded ? '重新获取裁判模型' : '获取裁判模型' }}</button></div><p v-if="judgeFetchedAt" class="small muted model-fetched">上次获取：{{ dateTime(judgeFetchedAt) }}</p><label for="judge-model">裁判模型</label><select id="judge-model" v-model="judgeModel" :disabled="!judgeModels.length"><option value="">{{ judgeLoaded && !judgeModels.length ? '未返回可用裁判模型' : '请获取并选择裁判模型' }}</option><option v-for="model in judgeModels" :key="model.id" :value="model.id">{{ model.id }}</option></select><div v-if="judgeError" class="alert error" role="alert">{{ judgeError }}</div></div></div>
          </div>
        </details>
      </div>
      <aside class="run-summary panel">
        <div class="panel-heading"><h2><Gauge :size="18" />本次检测</h2><span class="small muted">尚未开始</span></div>
        <div class="summary-body"><div class="summary-count"><strong>{{ number(plannedTests) }}</strong><span>项计划测试</span></div><p class="summary-equation">{{ selectedModels.length }} 个模型 × {{ caseIds.length }} 个测试 × {{ repeats }} 次</p><dl class="summary-list"><div><dt>已选分类</dt><dd>{{ selectedModules }} / {{ catalog?.modules.length ?? '—' }}</dd></div><div><dt>输出上限 / 次</dt><dd>{{ number(maxOutput) }} tokens</dd></div><div><dt>并发</dt><dd>{{ concurrency }} 个请求</dd></div><div><dt>模型裁判</dt><dd :class="{ 'accent-text': judgeEnabled }">{{ judgeEnabled ? '已启用 · 额外费用' : '未启用' }}</dd></div></dl><div class="cost-note"><Wallet :size="17" /><p>API 调用会消耗所选账户额度。实际费用以服务商账单为准；预览只估算规模，不发起测试。</p></div><div v-if="selectedCases.some(c => c.manual)" class="small muted summary-hint">部分测试需要人工评审，完成后可逐题评分。</div><div v-if="selectedCases.some(c => c.requires_vision)" class="small muted summary-hint">含视觉测试：不支持的模型将标记为 N/A。</div><div v-if="error && !preview" class="alert error" role="alert">{{ error }}</div><button class="button primary full-width" :disabled="!canPreview" @click="showPreview"><LoaderCircle v-if="busy" :size="17" class="spin" /><template v-else>预览并确认<ArrowRight :size="17" /></template></button><p class="summary-bottom">{{ !profileId ? '先添加一把 API 密钥' : !selectedModels.length ? '请获取并选择至少一个模型' : !caseIds.length ? '请至少选择一个测试项' : judgeEnabled && !judgeModel ? '请选择裁判密钥和模型' : '下一步确认后才会产生模型调用' }}</p></div>
      </aside>
    </div>
    <p class="page-footnote"><ShieldCheck :size="14" />指纹相似度不是真假概率，未知模型拒绝强行判断。编程测试只评估回答，不执行生成代码。</p>
    <ModalDialog v-if="preview && pending" title="确认这次模型检测" :busy="starting" wide @close="preview = null; pending = null; error = ''">
      <p class="muted modal-intro">以下规模来自本地服务预览。确认后将真实调用所选 API。</p>
      <div class="preview-metrics"><div><span>最多请求尝试</span><strong>{{ number(preview.worst_requests ?? preview.requests) }}</strong></div><div><span>预估输入 tokens</span><strong>{{ number(preview.estimated_input_tokens) }}</strong></div><div title="按基础请求估算；不含失败重发、指纹补采与分词器重试的输出"><span>输出合计上限（按基础请求）</span><strong>{{ number(preview.max_output_tokens) }}</strong></div></div>
      <dl class="confirmation-list"><div><dt>测试密钥</dt><dd>{{ profileName(pending.profile_id) }}</dd></div><div><dt>参与模型</dt><dd class="model-chip-list"><span v-for="model in pending.models" :key="model" class="badge neutral mono">{{ model }}</span></dd></div><div><dt>测试规模</dt><dd>{{ pending.case_ids.length }} 项 × {{ pending.repeats }} 次；并发 {{ pending.concurrency }}</dd></div><div><dt>裁判</dt><dd>{{ pending.judge ? `${profileName(pending.judge.profile_id)} / ${pending.judge.model}（额外花费）` : '关闭，不产生裁判调用' }}</dd></div><div><dt>推理档位</dt><dd><div v-for="model in pending.models" :key="model"><span class="mono">{{ model }}</span>：{{ pending.reasoning_effort?.[model] || '默认（不指定）' }}</div></dd></div>
<div v-if="pending.watermark"><dt>鹈鹕校验码</dt><dd>{{ pending.watermark.mode === 'custom' ? pending.watermark.value : '每次随机生成（开始后记录）' }}</dd></div></dl>
      <div v-if="preview.warnings.length" class="alert warning"><Info :size="18" /><ul><li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li></ul></div>
      <label class="consent"><input v-model="confirmed" type="checkbox" :disabled="starting" /><span>我已了解调用规模及可能产生的费用，同意将测试内容{{ pending.judge ? '及裁判所需回答' : '' }}发送至对应模型服务。</span></label>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <template #footer><button class="button" :disabled="starting" @click="preview = null; pending = null; error = ''">返回调整</button><button class="button primary" :disabled="!confirmed || starting" @click="start"><LoaderCircle v-if="starting" :size="16" class="spin" /><FlaskConical v-else :size="16" />{{ starting ? '正在创建…' : '确认开始测试' }}</button></template>
    </ModalDialog>
    <CaseEditor v-if="editingCase" :case-id="editingCase" @close="editingCase = ''" @saved="caseSaved" />
    <ModalDialog v-if="timeoutCase" :title="`最长等待时间：${timeoutCase.title}`" :busy="timeoutBusy" @close="timeoutCase = null">
      <form class="stack-form" @submit.prevent="saveTimeout()">
        <label for="timeout-minutes">单次请求最长等待（分钟）</label>
        <input id="timeout-minutes" v-model.number="timeoutMinutes" type="number" min="1" max="120" step="1" :disabled="timeoutBusy" autofocus />
        <p class="field-hint">默认 {{ timeoutCase.defaultMinutes }} 分钟，可设 1–120 分钟。高推理强度生成很慢，设太短会被提前判为超时；超时后不会自动重发。只影响之后的测试。</p>
      </form>
      <div v-if="timeoutError" class="alert error" role="alert">{{ timeoutError }}</div>
      <template #footer>
        <button type="button" class="button push-left" :disabled="timeoutBusy" @click="saveTimeout(true)">恢复默认</button>
        <button type="button" class="button" :disabled="timeoutBusy" @click="timeoutCase = null">取消</button>
        <button type="button" class="button primary" :disabled="timeoutBusy" @click="saveTimeout()"><LoaderCircle v-if="timeoutBusy" :size="15" class="spin" />保存</button>
      </template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.edit-tag { display: inline-flex; align-items: center; gap: 3px; border: 1px solid var(--primary); color: var(--primary-text); background: transparent; cursor: pointer; font-family: inherit; }
.edit-tag:hover { background: var(--primary-soft); }
.edited-tag { border-color: var(--warning); color: var(--warning); }
.model-fetched { margin: 0 0 8px; }
.push-left { margin-right: auto; }
.common-tests { margin-bottom: 20px; overflow: hidden; box-shadow: 0 10px 26px color-mix(in srgb, var(--primary) 6%, transparent); }
.common-tests .panel-heading { flex-wrap: wrap; }
.common-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: 16px 20px 20px; }
.common-grid .common-test { position: relative; overflow: hidden; border: 1px solid var(--border); border-radius: 12px; padding: 15px; background: linear-gradient(145deg, var(--surface) 58%, var(--primary-soft) 160%); transition: transform .22s cubic-bezier(.2,.75,.25,1), border-color .22s, box-shadow .22s, background .22s; }
.common-grid .common-test::after { content: ''; position: absolute; width: 110px; height: 110px; right: -58px; top: -58px; border-radius: 50%; background: color-mix(in srgb, var(--primary) 10%, transparent); opacity: 0; transform: scale(.75); transition: opacity .22s, transform .35s; pointer-events: none; }
.common-grid .common-test:hover { transform: translateY(-4px); border-color: color-mix(in srgb, var(--primary) 38%, var(--border)); box-shadow: 0 13px 24px color-mix(in srgb, var(--primary) 12%, transparent), 0 0 0 3px color-mix(in srgb, var(--primary) 6%, transparent); }
.common-grid .common-test:hover::after { opacity: 1; transform: scale(1.1); }
.common-grid .common-test.selected { background: linear-gradient(145deg, var(--selected), var(--primary-soft)); border-color: var(--primary); box-shadow: 0 7px 18px color-mix(in srgb, var(--primary) 13%, transparent); }
.common-test > span { min-width: 0; }
.common-title { display: block; font-weight: 600; }
.common-tags { display: flex; flex-wrap: wrap; gap: 4px; margin-top: 7px; }
.advanced-run:not([open]) > .step-heading { border-bottom: 0; }
.advanced-run:not([open]) > .step-heading > svg { transform: rotate(-90deg); }
.advanced-run .step-heading > div { min-width: 0; }
@media (max-width: 680px) { .common-grid { grid-template-columns: 1fr; padding: 14px 16px; } }
</style>

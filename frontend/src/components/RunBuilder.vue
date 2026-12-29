<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, Candy, Check, ChevronDown, CircleHelp, Clock3, Film, Fingerprint, FlaskConical, Gauge, Info, KeyRound, Layers3, LoaderCircle, PencilLine, Plus, Search, ShieldCheck, Sparkles, Wallet, X } from 'lucide-vue-next'
import type { Catalog, Profile, RetestDraft, TestPreset } from '../types'
import { api } from '../api'
import { MAX_MODELS, PELICAN, PELICAN_LIMITS, useRunDraft, validModelId } from '../useRunDraft'
import { dateTime, errorMessage, number } from '../utils'
import BudgetPanel from './BudgetPanel.vue'
import CaseEditor from './CaseEditor.vue'
import EffortSelect from './EffortSelect.vue'
import ModalDialog from './ModalDialog.vue'
import TestPresets from './TestPresets.vue'

const props = withDefaults(defineProps<{
  profiles: Profile[]; catalog: Catalog | null; loading: boolean; retestDraft?: RetestDraft | null; active?: boolean
}>(), { active: true })
const emit = defineEmits<{
  manageKeys: []; started: [id: string]; retry: []; catalogChanged: []; modelsChanged: []; notify: [message: string]; draftConsumed: []
}>()
const {
  profileId, activeProfile, activeProtocol, models, modelCache, modelLoading, modelError, modelSearch, filteredModels, selectedModels, fetchModels,
  caseIds, selectedCases, hasPelican, missingCases, repeats, maxOutput, pelicanLimit, concurrency, contextSize,
  reasoningEfforts, effortLevels, effortError, loadEfforts, watermarkMode, watermarkValue,
  judgeEnabled, judgeProfile, activeJudge, judgeModel, judgeModels, judgeCache, judgeLoading, judgeError,
  manualModel, manualJudge, manualModelIssue, manualJudgeIssue, addManualModel, unlistedModels, unlistedJudge, checkedModels, checkedJudge,
  issues, disabledReason, presetDisabledReason, needsRefresh, source, oldLimit, effectiveConfig, applyPreset,
  busy, starting, error, preview, pending, confirmed, canPreview, showPreview, start, invalidatePreview,
} = useRunDraft(props, {
  modelsChanged: () => emit('modelsChanged'), draftConsumed: () => emit('draftConsumed'), started: id => emit('started', id),
})

const editingCase = ref('')
const timeoutCase = ref<{ id: string; title: string; defaultMinutes: number } | null>(null)
const timeoutMinutes = ref<number | ''>('')
const timeoutBusy = ref(false)
const timeoutError = ref('')
const advancedPanel = ref<HTMLDetailsElement>()
watch([source, judgeEnabled], ([retest, judge]) => {
  if ((retest || judge) && advancedPanel.value) advancedPanel.value.open = true
}, { flush: 'post' })
watch([editingCase, timeoutCase], ([edit, waiting]) => {
  if (edit || waiting) invalidatePreview()
}, { flush: 'sync' })
function openTimeout(test: { id: string; title: string; displayName?: string; timeout_seconds?: number; default_timeout_seconds?: number }) {
  if (timeoutBusy.value) return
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
    if (timeoutCase.value === item) timeoutCase.value = null
    caseSaved(saved.timeout_edited ? `已把「${item.title}」的最长等待改为 ${Math.round(saved.timeout_seconds / 60)} 分钟。` : `「${item.title}」已恢复默认等待时间。`)
  } catch (e) { if (timeoutCase.value === item) timeoutError.value = errorMessage(e) }
  finally { timeoutBusy.value = false }
}
function caseSaved(message: string) { emit('notify', message); emit('catalogChanged') }

watch(() => props.active, active => {
  if (!active) {
    editingCase.value = ''; timeoutCase.value = null; invalidatePreview()
  }
})
const commonDefinitions = [
  { id: PELICAN, name: '鹈鹕动画', icon: Film },
  { id: 'fingerprint.modeltrace', name: '模型指纹', icon: Fingerprint },
  { id: 'ability.candy', name: '经典糖果', icon: Candy },
  { id: 'compatibility.degrade', name: 'gpt-6.3-astra 专用检测', icon: Gauge },
]
const commonIds = new Set(commonDefinitions.map(item => item.id))
const commonCases = computed(() => commonDefinitions.flatMap(item => {
  const test = props.catalog?.cases.find(test => test.id === item.id)
  return test ? [{ ...test, icon: item.icon, displayName: test.title_edited ? test.title : item.name }] : []
}))
const otherModules = computed(() => props.catalog?.modules.filter(module => moduleCases(module.id).length > 0) || [])
const otherCount = computed(() => caseIds.value.filter(id => !commonIds.has(id)).length)
const profileName = (id: string) => props.profiles.find(p => p.id === id)?.name || '已失效的连接'
const moduleCases = (id: string) => props.catalog?.cases.filter(c => c.module === id && !commonIds.has(c.id)) || []
const moduleSelected = (id: string) => moduleCases(id).filter(c => caseIds.value.includes(c.id)).length
function toggleModule(id: string) {
  const ids = moduleCases(id).map(c => c.id)
  caseIds.value = ids.every(id => caseIds.value.includes(id)) ? caseIds.value.filter(id => !ids.includes(id)) : [...new Set([...caseIds.value, ...ids])]
}
const searchSelection = computed(() => [...new Set([...selectedModels.value, ...filteredModels.value])])
function selectMatches() {
  if (!source.value && searchSelection.value.length <= MAX_MODELS) selectedModels.value = searchSelection.value
}
function removeModel(model: string) {
  if (source.value) return
  selectedModels.value = selectedModels.value.filter(id => id !== model)
  delete reasoningEfforts.value[model]
}
function setEffort(model: string, level: string) {
  if (source.value) return
  // 模型 ID 可能含 __proto__ 等特殊属性，使用无原型映射并整体替换。
  const next = Object.assign(Object.create(null), reasoningEfforts.value)
  if (level) next[model] = level
  else delete next[model]
  reasoningEfforts.value = next
}
function loadPreset(preset: TestPreset) {
  applyPreset(preset)
  emit('notify', `已套用「${preset.name}」，仅填入配置，尚未开始测试。`)
}
function confirmLimit(id: string) {
  const limits = preview.value?.case_limits
  return limits && Object.hasOwn(limits, id) ? `${number(limits[id])} tokens` : '未提供上限'
}
</script>

<template>
  <section class="view run-builder">
    <header class="page-heading">
      <div><h1>{{ source ? '单题重测' : '新建测试' }}</h1><p>先选题和模型，核对请求次数与输出上限后再开始。</p></div>
      <TestPresets v-if="active" :key="source?.resultId" :config="effectiveConfig" :profiles="profiles" :disabled-reason="presetDisabledReason"
        :disabled="busy || starting || !!preview" @apply="loadPreset" @notify="emit('notify', $event)" />
    </header>
    <div v-if="issues.length" class="alert warning repair-list" role="alert">
      <Info :size="18" />
      <div><strong>请先核对以下配置</strong><ul><li v-for="issue in issues" :key="issue">{{ issue }}</li></ul>
        <p>{{ source ? '可刷新列表或在下方核对原模型 ID。如需更换，请先转为普通测试。' : '列表外的模型可在下方手动核对。其他失效项请重新选择或移除。' }}</p>
        <button v-if="missingCases.length && !source" class="text-button" @click="caseIds = caseIds.filter(id => !missingCases.includes(id))">移除失效题目</button>
      </div>
    </div>
    <div class="builder-layout">
      <div class="builder-sections">
        <section v-if="!catalog" class="panel section-body">
          <div v-if="loading" class="loading-line"><LoaderCircle class="spin" :size="19" />正在加载测试目录…</div>
          <div v-else class="inline-empty"><Info :size="22" /><strong>测试目录暂不可用</strong><button class="button" @click="emit('retry')">重新加载</button></div>
        </section>
        <section v-if="source" class="panel retest-panel" aria-labelledby="retest-title">
          <div class="panel-heading">
            <h2 id="retest-title">{{ selectedCases[0]?.title || caseIds[0] }}</h2>
            <button class="text-button" @click="source = null">转为普通测试</button>
          </div>
          <div class="section-body">
            <p><strong>{{ profileName(profileId) }}</strong> · <span class="mono">{{ selectedModels.join('、') }}</span> · 仅重测一次</p>
            <div class="budget-delta" aria-live="polite">
              <span>单题输出上限</span>
              <span>原 {{ oldLimit == null ? '未记录' : `${number(oldLimit)} tokens` }}</span><ArrowRight :size="16" /><strong>{{ hasPelican ? `本次 ${number(pelicanLimit)} tokens` : '本次以逐题预览为准' }}</strong>
            </div>
            <p class="field-hint">使用当前题目重新生成，可能再次计费。新报告会关联原记录，不续写、不覆盖原回答。提高上限可能增加费用，也不能保证完整输出。</p>
            <button v-if="selectedCases[0]?.timeout_seconds" class="micro-tag edit-tag retest-time" :disabled="timeoutBusy" @click="openTimeout(selectedCases[0])">
              <Clock3 :size="13" />最长等 {{ Math.round(selectedCases[0].timeout_seconds / 60) }} 分钟 · 修改本题等待时间
            </button>
          </div>
        </section>
        <section v-else-if="catalog && commonCases.length" class="panel common-tests" aria-labelledby="common-tests-title">
          <div class="panel-heading">
            <h2 id="common-tests-title">常用测试</h2>
            <div class="button-row">
              <button class="text-button" @click="caseIds = commonCases.map(test => test.id)">仅选常用项</button>
              <button class="text-button muted" :disabled="!caseIds.length" @click="caseIds = []">清空</button>
            </div>
          </div>
          <div class="common-grid">
            <article v-for="test in commonCases" :key="test.id" class="common-test" :class="{ selected: caseIds.includes(test.id) }">
              <label class="case-option">
                <span class="case-icon"><component :is="test.icon" :size="19" /></span>
                <span class="common-title">{{ test.displayName }}</span>
                <input v-model="caseIds" type="checkbox" :value="test.id" />
                <span v-if="test.description && test.description !== test.displayName && test.description !== test.title" class="case-description">{{ test.description }}</span>
              </label>
              <div class="common-tags">
                <span v-if="test.edited" class="micro-tag edited-tag">已修改</span>
                <span v-if="test.manual" class="micro-tag">人工评审</span>
                <span v-if="test.requires_vision" class="micro-tag">需要视觉</span>
                <button v-if="test.editable" class="micro-tag edit-tag" :aria-label="`编辑题目：${test.displayName}`" @click="editingCase = test.id"><PencilLine :size="13" />编辑题目</button>
                <button v-if="test.timeout_seconds" class="micro-tag edit-tag" :class="{ 'edited-tag': test.timeout_edited }" :aria-label="`修改${test.displayName}最长等待，当前 ${Math.round(test.timeout_seconds / 60)} 分钟`" @click="openTimeout(test)">
                  <Clock3 :size="13" />最长等 {{ Math.round(test.timeout_seconds / 60) }} 分钟
                </button>
              </div>
            </article>
          </div>
        </section>
        <section v-if="hasPelican" class="panel pelican-config" aria-labelledby="pelican-title">
          <div class="panel-heading">
            <h2 id="pelican-title"><Film :size="17" />鹈鹕动画设置</h2>
            <button v-if="source && pelicanLimit < PELICAN_LIMITS[0]" class="text-button" @click="pelicanLimit = PELICAN_LIMITS[0]">改用 32,768</button>
          </div>
          <div class="section-body">
            <div class="parameters-grid">
              <div>
                <label for="pelican-limit">每次输出上限（tokens）</label>
                <select id="pelican-limit" v-model.number="pelicanLimit">
                  <option v-for="limit in PELICAN_LIMITS" :key="limit" :value="limit">{{ number(limit) }}{{ limit === PELICAN_LIMITS[0] ? ' · 新建默认' : '' }}</option>
                </select>
              </div>
              <div>
                <label for="watermark-mode">画面校验码</label>
                <select id="watermark-mode" v-model="watermarkMode"><option value="random">每次随机生成</option><option value="custom">自定义校验码</option></select>
              </div>
              <div v-if="watermarkMode === 'custom'">
                <label for="watermark-value">自定义校验码</label>
                <input id="watermark-value" v-model="watermarkValue" maxlength="16" placeholder="3–16 位字母或数字" autocomplete="off" />
              </div>
            </div>
            <p class="field-hint">本题独立计量，推理也可能占用输出额度。延长等待不会增加额度；较高上限可能增加费用或被服务商拒绝，不会自动降档重发。</p>
            <p class="field-hint">报告只核对校验码的静态文字，右下角是否显示、动画是否正常需人工查看。</p>
          </div>
        </section>
        <section class="panel connection-panel">
          <div class="step-heading">
            <span class="step-number">01</span><div><h2>连接与模型</h2><p>{{ source ? '可重新获取列表，或手动核对原模型 ID。' : '可获取模型列表，也可直接填写模型 ID。' }}</p></div>
            <button class="text-button push-right" @click="emit('manageKeys')"><Plus :size="15" />管理连接</button>
          </div>
          <div class="section-body">
            <div v-if="!profiles.length" class="inline-empty">
              <KeyRound :size="24" /><div><strong>还没有可用的连接</strong><p>添加服务地址和 API 密钥后获取模型。</p></div>
              <button class="button" @click="emit('manageKeys')">添加连接<ArrowRight :size="15" /></button>
            </div>
            <template v-else>
              <label for="run-profile">测试连接</label>
              <div class="input-action">
                <select id="run-profile" v-model="profileId" :disabled="!!source">
                  <option v-if="!activeProfile" :value="profileId" disabled>{{ profileId ? '原连接已失效' : '请选择连接' }}</option>
                  <option v-for="p in profiles" :key="p.id" :value="p.id">{{ p.name }} · {{ p.protocol }}</option>
                </select>
                <button class="button" :disabled="modelLoading || !activeProfile" @click="fetchModels()">
                  <LoaderCircle v-if="modelLoading" :size="16" class="spin" /><Layers3 v-else :size="16" />{{ modelLoading ? '获取中' : modelCache ? '重新获取' : '获取模型' }}
                </button>
              </div>
              <p v-if="modelCache?.fetched_at" class="field-hint model-fetched">本机列表 · {{ dateTime(modelCache.fetched_at) }} 更新 · {{ models.length }} 个模型</p>
              <div v-if="modelError" class="alert error" role="alert">{{ modelError }}</div>
              <div v-if="modelCache && !source" class="model-picker">
                <div class="filter-bar">
                  <div class="search-input"><Search :size="16" /><input v-model="modelSearch" type="search" aria-label="搜索可用模型" placeholder="搜索模型名称…" /></div>
                  <span class="small muted">已选 <strong>{{ selectedModels.length }}</strong> / {{ MAX_MODELS }}</span>
                </div>
                <div class="selection-actions">
                  <button class="text-button" :disabled="!filteredModels.length || searchSelection.length > MAX_MODELS || searchSelection.length === selectedModels.length" @click="selectMatches">选择搜索结果</button>
                  <span v-if="searchSelection.length > MAX_MODELS">请缩小范围或单选</span>
                  <button class="text-button muted push-right" :disabled="!selectedModels.length" @click="selectedModels = []">清空选择</button>
                </div>
                <div v-if="filteredModels.length" class="model-options">
                  <label v-for="id in filteredModels" :key="id" class="model-option" :class="{ selected: selectedModels.includes(id) }">
                    <input v-model="selectedModels" type="checkbox" :value="id" :disabled="selectedModels.length >= MAX_MODELS && !selectedModels.includes(id)" />
                    <span class="mono">{{ id }}</span><Check v-if="selectedModels.includes(id)" :size="15" class="selected-check" />
                  </label>
                </div>
                <p v-else class="empty-line">{{ models.length ? '没有匹配的模型，试试其他关键词。' : '服务未返回可用模型，请检查连接权限与协议。' }}</p>
              </div>
              <details v-if="activeProfile && !source" class="manual-id" :open="!models.length">
                <summary><PencilLine :size="15" />手动添加模型 ID<ChevronDown :size="15" /></summary>
                <form class="input-action" @submit.prevent="addManualModel()">
                  <input id="manual-model" v-model="manualModel" aria-label="手动输入模型 ID" aria-describedby="manual-model-hint"
                    placeholder="完整的模型 ID，请勿填密钥" autocomplete="off" autocapitalize="none" spellcheck="false" :aria-invalid="!!manualModel && !!manualModelIssue" />
                  <button type="submit" class="button" :disabled="modelLoading || !!manualModelIssue"><Plus :size="15" />加入已选</button>
                </form>
                <p id="manual-model-hint" class="field-hint" role="status">{{ (manualModel && manualModelIssue) || '添加后请在下方核对。列表外的模型仅本次使用，不写入列表或方案。' }}</p>
              </details>
            </template>
            <div v-if="selectedModels.length" class="effort-picker">
              <h3>已选模型与推理档位</h3>
              <p v-if="source" class="field-hint">单题重测按原模型与推理档位运行，不追加裁判。请在预览时核对当前连接。需修改请先转为普通测试。</p>
              <p v-else class="field-hint">默认不指定档位，设置高档位可能增加等待时间和用量。</p>
              <div v-if="effortError" class="alert warning" role="alert">{{ effortError }}<button class="text-button" @click="loadEfforts()">重试</button></div>
              <div v-for="model in selectedModels" :key="model" class="chosen-row">
                <EffortSelect :model-value="reasoningEfforts[model]" :model="model" :protocol="activeProtocol" :levels="effortLevels" :locked="!!source" @update:model-value="setEffort(model, $event)" />
                <button v-if="!source" class="icon-button" :aria-label="`移除模型：${model}`" title="移除模型" @click="removeModel(model)"><X :size="16" /></button>
                <label v-if="activeProfile && unlistedModels.includes(model) && validModelId(model)" class="check-row model-check">
                  <input v-model="checkedModels" type="checkbox" autocomplete="off" :value="model" :disabled="modelLoading" :aria-label="`已核对模型 ID：${model}`" />
                  <span>我已核对此连接的模型 ID，仅本次使用</span>
                </label>
              </div>
            </div>
          </div>
        </section>
        <details v-if="!source && catalog" class="panel advanced-run">
          <summary class="step-heading">
            <span class="step-number">02</span><div><h2>其他测试</h2><p>{{ otherModules.length }} 个分类 · 不含常用项</p></div>
            <span class="badge neutral push-right">已选 {{ otherCount }} 题</span><ChevronDown class="muted" :size="18" />
          </summary>
          <div class="section-body">
            <div class="selection-actions catalog-actions">
              <span>共选 {{ caseIds.length }} 题（含常用项）</span>
              <button class="text-button muted push-right" :disabled="!caseIds.length" @click="caseIds = []">清空选择</button>
            </div>
            <div class="module-grid">
              <details v-for="module in otherModules" :key="module.id" class="module-card">
                <summary>
                  <input type="checkbox" :aria-label="`选择其他测试中的${module.name}全部项目`" :checked="moduleSelected(module.id) === moduleCases(module.id).length"
                    :indeterminate="moduleSelected(module.id) > 0 && moduleSelected(module.id) < moduleCases(module.id).length" @click.stop @change="toggleModule(module.id)" />
                  <span>{{ module.name }}</span><span class="module-count">{{ moduleSelected(module.id) }}/{{ moduleCases(module.id).length }}</span><ChevronDown :size="14" />
                </summary>
                <p v-if="module.description !== module.name" class="module-description">{{ module.description }}</p>
                <div class="case-list">
                  <div v-for="test in moduleCases(module.id)" :key="test.id" class="module-case">
                    <label class="case-option">
                      <input v-model="caseIds" type="checkbox" :value="test.id" />
                      <span>
                        <span class="case-title">{{ test.title }}<span v-if="test.manual" class="micro-tag">人工</span><span v-if="test.requires_vision" class="micro-tag">视觉</span><span v-if="test.edited" class="micro-tag edited-tag">已修改</span></span>
                        <span v-if="test.description && test.description !== test.title" class="case-description">{{ test.description }}</span>
                      </span>
                    </label>
                    <div v-if="test.editable || test.timeout_seconds" class="case-actions">
                      <button v-if="test.editable" class="micro-tag edit-tag" :aria-label="`编辑题目：${test.title}`" @click="editingCase = test.id"><PencilLine :size="13" />编辑</button>
                      <button v-if="test.timeout_seconds" class="micro-tag edit-tag" :class="{ 'edited-tag': test.timeout_edited }" :aria-label="`修改${test.title}最长等待，当前 ${Math.round(test.timeout_seconds / 60)} 分钟`" @click="openTimeout(test)">
                        <Clock3 :size="13" />最长等 {{ Math.round(test.timeout_seconds / 60) }} 分钟
                      </button>
                    </div>
                  </div>
                </div>
              </details>
            </div>
            <p v-if="!otherModules.length" class="small muted">暂无其他测试。</p>
            <p class="field-hint footnote"><CircleHelp :size="14" />N/A 表示接口或模型不支持该项测试。</p>
          </div>
        </details>
        <details ref="advancedPanel" class="panel advanced-run" :open="!!source">
          <summary class="step-heading">
            <span class="step-number">{{ source ? '02' : '03' }}</span>
            <div><h2>高级运行参数</h2><p>重复 {{ repeats }} 次 · 并发 {{ concurrency }} · 裁判{{ judgeEnabled ? '开启（额外费用）' : '关闭' }}</p></div>
            <ChevronDown class="muted push-right" :size="18" />
          </summary>
          <div class="section-body">
            <div class="parameters-grid">
              <div>
                <label for="repeats">每题重复</label>
                <select id="repeats" v-model.number="repeats" :disabled="!!source"><option :value="1">1 次 · 快速检查</option><option :value="2">2 次 · 观察波动</option><option :value="3">3 次 · 稳定性对照</option></select>
              </div>
              <div>
                <label for="concurrency">并发请求</label>
                <select id="concurrency" v-model.number="concurrency"><option :value="1">1 · 串行</option><option :value="2">2 · 标准</option><option :value="3">3 · 并行</option></select>
              </div>
              <div>
                <label for="max-output">通用输出上限（tokens）</label>
                <input id="max-output" v-model.number="maxOutput" type="number" min="128" max="8192" step="1" required />
                <p class="field-hint">128–8,192，不影响鹈鹕动画。其他题可能另有上下限，以预览为准。</p>
              </div>
              <div>
                <label for="context-size">长上下文测试规模</label>
                <select id="context-size" v-model.number="contextSize"><option :value="4096">4,096 tokens</option><option :value="8192">8,192 tokens</option></select>
                <p class="field-hint">不是服务商模型的上下文窗口声明。</p>
              </div>
            </div>
            <div v-if="!source" class="judge-section">
              <label class="switch-label" for="judge-enabled">
                <span><strong><Sparkles :size="16" />启用模型裁判</strong><span class="field-hint">仅用于静态 SVG 作品，HTML 动画始终人工评审。</span></span>
                <input id="judge-enabled" v-model="judgeEnabled" type="checkbox" role="switch" class="switch" />
              </label>
              <div v-if="judgeEnabled" class="judge-fields">
                <div class="alert warning"><Wallet :size="17" /><span>静态 SVG 作品与对应题面会发送给裁判，产生额外调用与费用。可使用独立连接。</span></div>
                <label for="judge-profile">裁判连接</label>
                <div class="input-action">
                  <select id="judge-profile" v-model="judgeProfile">
                    <option value="">选择连接</option>
                    <option v-if="judgeProfile && !activeJudge" :value="judgeProfile" disabled>原裁判连接已失效</option>
                    <option v-for="p in profiles" :key="p.id" :value="p.id">{{ p.name }} · {{ p.protocol }}</option>
                  </select>
                  <button class="button" :disabled="!activeJudge || judgeLoading" @click="fetchModels(true)">
                    <LoaderCircle v-if="judgeLoading" :size="15" class="spin" />{{ judgeLoading ? '获取中' : judgeCache ? '重新获取裁判模型' : '获取裁判模型' }}
                  </button>
                </div>
                <p v-if="judgeCache?.fetched_at" class="field-hint model-fetched">本机列表 · {{ dateTime(judgeCache.fetched_at) }} 更新</p>
                <label for="judge-model">裁判模型</label>
                <select id="judge-model" v-model="judgeModel" :disabled="!judgeModels.length && !judgeModel">
                  <option value="">{{ judgeCache && !judgeModels.length ? '未返回可用裁判模型' : '请选择裁判模型' }}</option>
                  <option v-if="unlistedJudge" :value="judgeModel" disabled>{{ judgeModel }} · {{ checkedJudge ? '仅本次' : '待核对' }}</option>
                  <option v-for="model in judgeModels" :key="model" :value="model">{{ model }}</option>
                </select>
                <div v-if="judgeError" class="alert error" role="alert">{{ judgeError }}</div>
                <details v-if="activeJudge" class="manual-id" :open="!judgeModels.length">
                  <summary><PencilLine :size="15" />手动填写裁判模型 ID<ChevronDown :size="15" /></summary>
                  <form class="input-action" @submit.prevent="addManualModel(true)">
                    <input id="manual-judge" v-model="manualJudge" aria-label="手动输入裁判模型 ID" aria-describedby="manual-judge-hint"
                      placeholder="完整的模型 ID，请勿填密钥" autocomplete="off" autocapitalize="none" spellcheck="false" :aria-invalid="!!manualJudge && !!manualJudgeIssue" />
                    <button type="submit" class="button" :disabled="judgeLoading || !!manualJudgeIssue">设为裁判</button>
                  </form>
                  <p id="manual-judge-hint" class="field-hint" role="status">{{ (manualJudge && manualJudgeIssue) || '列表外的裁判仅本次使用，不写入列表或方案。' }}</p>
                </details>
                <label v-if="activeJudge && unlistedJudge && validModelId(judgeModel)" class="check-row model-check">
                  <input v-model="checkedJudge" type="checkbox" autocomplete="off" :disabled="judgeLoading" :aria-label="`已核对裁判模型 ID：${judgeModel}`" />
                  <span>我已核对此连接的裁判模型 <code class="mono">{{ judgeModel }}</code>，仅本次使用</span>
                </label>
              </div>
            </div>
          </div>
        </details>
        <p class="page-footnote"><ShieldCheck :size="14" />指纹只说明库内最像谁，不是真假概率。编程测试只评估回答，不执行生成代码。</p>
      </div>
      <BudgetPanel :config="effectiveConfig" :cases="selectedCases" :busy="busy || starting" :error="preview ? '' : error"
        :can-preview="canPreview" :disabled-reason="disabledReason" :needs-refresh="needsRefresh" @refresh="emit('modelsChanged')" @preview="showPreview" />
    </div>

    <ModalDialog v-if="preview?.profile && pending" :title="source ? '确认单题重测' : '确认这次模型检测'" :busy="starting" wide @close="invalidatePreview">
      <p class="muted modal-intro">{{ source ? '将创建关联报告，不覆盖原报告。' : '以下为本地服务预览。' }}确认后将按当前配置请求模型服务，可能产生费用。</p>
      <div class="preview-metrics">
        <div><span>基础请求</span><strong>{{ number(preview.requests) }} 次</strong></div>
        <div><span>最多请求（含重试）</span><strong>{{ preview.worst_requests == null ? '未知' : `${number(preview.worst_requests)} 次` }}</strong></div>
        <div><span>最坏输出上限（tokens）</span><strong>{{ preview.worst_output_tokens == null ? '未知' : number(preview.worst_output_tokens) }}</strong></div>
      </div>
      <p v-if="preview.worst_output_tokens === null" class="alert warning">包含未设置输出上限的探测，全部请求的输出总量和费用无法预估。</p>
      <dl class="confirmation-list">
        <div><dt>测试连接</dt><dd>{{ preview.profile.name }} · {{ preview.profile.protocol }}<div class="mono">{{ preview.profile.base_url }}</div></dd></div>
        <div><dt>模型与档位</dt><dd><div v-for="model in pending.models" :key="model"><span class="mono">{{ model }}</span> · {{ pending.reasoning_effort?.[model] || '默认（不指定）' }}<span v-if="unlistedModels.includes(model)"> · 手动核对</span></div></dd></div>
        <div><dt>测试规模</dt><dd>{{ pending.models.length }} 个模型 × {{ pending.case_ids.length }} 道题 × {{ pending.repeats }} 次 · 并发 {{ pending.concurrency }}</dd></div>
        <div><dt>输入估算</dt><dd>{{ preview.estimated_input_tokens == null ? '动态输入，无法可靠估算' : `${number(preview.estimated_input_tokens)} tokens` }}</dd></div>
        <div v-if="preview.worst_output_tokens != null"><dt>基础输出</dt><dd>输出合计上限（按基础请求） · {{ number(preview.max_output_tokens) }} tokens</dd></div>
        <div v-if="source"><dt>本题输出上限</dt><dd>
          原 {{ oldLimit == null ? '未记录' : number(oldLimit) }} → 本次 {{ confirmLimit(pending.case_ids[0]) }}
          <span v-if="oldLimit != null && preview.case_limits && preview.case_limits[pending.case_ids[0]] <= oldLimit" class="cell-sub">本题实际输出上限未提高，重测仍可能截断并计费。</span>
        </dd></div>
        <div><dt>逐题上限</dt><dd class="limit-rows"><div v-for="test in selectedCases" :key="test.id"><span>{{ test.title }}</span><strong>{{ confirmLimit(test.id) }}</strong></div></dd></div>
        <div><dt>裁判</dt>
          <dd v-if="pending.judge && preview.judge_profile">
            {{ preview.judge_profile.name }} · {{ preview.judge_profile.protocol }}<div class="mono">{{ preview.judge_profile.base_url }}</div>
            <span class="mono">{{ pending.judge.model }}</span><span v-if="unlistedJudge"> · 手动核对</span>（额外花费）
          </dd>
          <dd v-else>关闭，不产生裁判调用</dd>
        </div>
        <div v-if="pending.watermark"><dt>鹈鹕校验码</dt><dd>{{ pending.watermark.mode === 'custom' ? pending.watermark.value : '每次随机生成（开始后记录）' }}</dd></div>
      </dl>
      <div v-if="preview.warnings.length" class="alert warning"><Info :size="18" /><ul><li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li></ul></div>
      <label class="consent"><input v-model="confirmed" type="checkbox" :disabled="starting" /><span>我已了解请求规模及可能产生的费用，同意将测试内容{{ pending.judge ? '及裁判所需回答' : '' }}发送至对应模型服务。</span></label>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <template #footer>
        <button class="button" :disabled="starting" @click="invalidatePreview">返回调整</button>
        <button class="button primary" :disabled="!confirmed || starting" @click="start">
          <LoaderCircle v-if="starting" :size="16" class="spin" /><FlaskConical v-else :size="16" />{{ starting ? '正在创建…' : source ? '确认单题重测' : '确认开始测试' }}
        </button>
      </template>
    </ModalDialog>
    <CaseEditor v-if="editingCase" :case-id="editingCase" @close="editingCase = ''" @saved="caseSaved" />
    <ModalDialog v-if="timeoutCase" :title="`最长等待时间：${timeoutCase.title}`" :busy="timeoutBusy" @close="timeoutCase = null">
      <form class="stack-form" @submit.prevent="saveTimeout()">
        <label for="timeout-minutes">单次请求最长等待（分钟）</label>
        <input id="timeout-minutes" v-model.number="timeoutMinutes" type="number" min="1" max="120" step="1" :disabled="timeoutBusy" autofocus />
        <p class="field-hint">默认 {{ timeoutCase.defaultMinutes }} 分钟，可设 1–120 分钟。延长等待不会提高输出上限，单次超时不自动重发。保存后适用于本题之后的所有测试。</p>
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
.run-builder { overflow-wrap: anywhere; }
.run-builder .page-heading, .run-builder .panel-heading, .selection-actions { flex-wrap: wrap; }
.builder-layout, .builder-sections { gap: var(--content-gap, 20px); }
.builder-sections { grid-template-columns: minmax(0, 1fr); }
.builder-sections :is(.panel, .step-heading > div, .parameters-grid > div, .inline-empty > div, select, .module-card, .module-card > summary span) { min-width: 0; }
.builder-sections .step-heading { flex-wrap: wrap; }
.builder-sections .step-heading > div { flex: 1 1 138px; }
.advanced-run:not([open]) > .step-heading { border-bottom: 0; }
.advanced-run:not([open]) > .step-heading > svg { transform: rotate(-90deg); }
.advanced-run .step-heading > svg { transition: transform .2s; }
.common-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; padding: var(--panel-pad, 18px); }
.common-test { display: flex; flex-direction: column; position: relative; isolation: isolate; border: 1px solid var(--border); border-radius: 15px; background: linear-gradient(135deg, var(--surface), var(--surface-subtle)); transition: transform .22s, border-color .2s, box-shadow .22s; }
.common-test.selected { border-color: var(--primary); background: linear-gradient(140deg, var(--primary-soft), color-mix(in srgb, var(--primary-soft) 42%, var(--surface))); }
.common-test:focus-within { border-color: var(--focus); }
.common-test .case-option { flex: 1; display: grid; grid-template-columns: auto minmax(0, 1fr) auto; gap: 8px 10px; align-content: start; align-items: center; padding: 15px; background: none; }
.common-test .case-option::after { content: ""; position: absolute; inset: 0; border-radius: inherit; }
.common-test input { position: relative; z-index: 1; margin: 0; }
.common-title { font-weight: 600; line-height: 1.45; }
.case-icon { display: grid; place-items: center; width: 33px; aspect-ratio: 1; border-radius: 11px; background: var(--primary-soft); color: var(--primary-text); transition: background .22s, color .22s; }
.selected .case-icon { background: var(--primary); color: var(--on-primary); }
.common-test .case-description { grid-column: 1 / -1; font-size: calc(12px * var(--font-scale, 1)); margin: 0; }
.common-tags, .case-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.common-tags:not(:empty) { padding: 0 15px 14px; }
.edit-tag { z-index: 1; position: relative; display: inline-flex; gap: 4px; align-items: center; min-height: 28px; padding: 3px 7px; border: 1px solid color-mix(in srgb, var(--primary) 27%, var(--border)); border-radius: 8px; color: var(--primary-text); background: var(--surface); cursor: pointer; font-family: inherit; font-size: calc(11px * var(--font-scale, 1)); white-space: normal; }
.edit-tag:hover { border-color: var(--primary); background: var(--primary-soft); }
.edited-tag { border-color: var(--warning); color: var(--warning); }
.module-case + .module-case { border-top: 1px solid var(--border); }
.case-actions { padding: 0 0 9px 26px; }
.module-case .case-option > span { min-width: 0; }
.model-fetched { margin-top: 8px; }
.manual-id { margin-top: 12px; }
.manual-id summary { display: flex; align-items: center; gap: 6px; min-height: 36px; color: var(--primary-text); font-size: calc(12px * var(--font-scale, 1)); cursor: pointer; }
.manual-id[open] summary svg:last-child { transform: rotate(180deg); }
.manual-id input, .model-check span { min-width: 0; }
.manual-id .field-hint { margin-top: 5px; }
.model-check { grid-column: 1 / -1; padding: 9px 11px; border-radius: 9px; background: var(--primary-soft); font-size: calc(12px * var(--font-scale, 1)); }
.effort-picker h3 { font-size: calc(14px * var(--font-scale, 1)); }
.chosen-row { display: grid; grid-template-columns: minmax(0, 1fr) auto; align-items: center; gap: 8px; padding: 10px 0; }
.chosen-row + .chosen-row { border-top: 1px solid var(--border); }
.chosen-row .icon-button:hover { color: var(--danger); }
.model-picker .model-options { max-height: 15rem; scroll-padding-block: 6px; }
.model-option:has(input:disabled) { opacity: .65; cursor: not-allowed; }
.retest-panel { background: linear-gradient(115deg, var(--primary-soft), var(--surface) 86%); }
.retest-panel .panel-heading { border: none; padding-bottom: 0; }
.retest-panel .section-body { padding-top: 10px; }
.retest-time { margin-top: 10px; }
.budget-delta { display: flex; flex-wrap: wrap; gap: 6px 10px; align-items: center; margin: 12px 0; }
.budget-delta strong, .limit-rows strong { color: var(--primary-text); font-variant-numeric: tabular-nums; }
.pelican-config .field-hint { margin-top: 10px; }
.repair-list { overflow-wrap: anywhere; margin-bottom: var(--content-gap, 20px); }
.repair-list > div { min-width: 0; }
.repair-list ul { margin-block: 6px; padding-left: 18px; }
.push-left { margin-right: auto; }
.limit-rows > div { display: flex; gap: 3px 12px; justify-content: space-between; flex-wrap: wrap; }
.limit-rows > div + div { border-top: 1px solid var(--border); padding-top: 6px; margin-top: 6px; }
.preview-metrics { grid-template-columns: repeat(3, minmax(0, 1fr)); overflow-wrap: anywhere; }
.preview-metrics strong { font-size: calc(19px * var(--font-scale, 1)); }
.run-builder :is(input, select, button, summary) { scroll-margin-block: 100px 130px; }
@media (hover:hover) { .common-grid .common-test:hover { transform: translateY(-3px); border-color: var(--primary); box-shadow: 0 8px 20px color-mix(in srgb, var(--primary) 11%, transparent); } }
@media (pointer:coarse) { .edit-tag { min-height: 36px; } }
@media (min-width: 1251px) { .run-builder .builder-layout { grid-template-columns: minmax(0, 1fr) clamp(285px, 23vw, 335px); } }
@media (max-width: 1050px) { .run-builder .builder-layout { display: block; } }
@media (max-width: 640px) {
  .common-grid, .builder-sections .parameters-grid { grid-template-columns: minmax(0, 1fr); }
  .common-grid { padding: 14px; gap: 10px; }
  .common-test .case-option { padding: 12px; }
  .common-tags:not(:empty) { padding: 0 12px 12px; }
  .preview-metrics { grid-template-columns: minmax(0, 1fr); }
  .preview-metrics > div { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 4px; }
  .preview-metrics strong { margin: 0; font-size: calc(16px * var(--font-scale, 1)); }
  .preview-metrics span { font-size: calc(11px * var(--font-scale, 1)); }
}
@media (max-width: 480px) {
  .run-builder :deep(.modal-foot) { flex-wrap: wrap; }
  .run-builder :deep(.modal-foot) .button { min-width: 0; white-space: normal; padding-inline: 9px; }
  .input-action { flex-direction: column; }
  .input-action select { flex: auto; }
  .filter-bar { flex-wrap: wrap; gap: 8px; }
  .filter-bar .search-input { flex-basis: 100%; }
  .confirmation-list > div { grid-template-columns: minmax(0, 1fr); gap: 3px; }
  .advanced-run .step-heading .badge { display: none; }
}
</style>

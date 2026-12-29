<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { ArrowLeft, CircleAlert, ClipboardCheck, Clock3, Download, FileJson, LoaderCircle, Radio, RefreshCw, RotateCcw, Search, Square, WifiOff } from 'lucide-vue-next'
import type { Catalog, Profile, RescorePreview, ResultStatus, RetestDraft, TestResult } from '../types'
import { api, ApiError } from '../api'
import { categoryComparison, dateTime, displayStatus, errorMessage, number, resultLabels, retestDraft, runLabels } from '../utils'
import { previewLaunch, useRunReport } from '../useRunReport'
import ModalDialog from './ModalDialog.vue'
import ResultItem from './ResultItem.vue'
import ReportSummary from './ReportSummary.vue'

const props = defineProps<{ id: string; catalog: Catalog | null; profiles?: Profile[] }>()
const emit = defineEmits<{
  back: []; notify: [message: string]; schedule: [id: string]; started: [id: string]; openRun: [id: string]; retest: [draft: RetestDraft]
}>()
const { run, live, loading, error, phase, elapsed, streamState, refresh } = useRunReport(() => props.id)
const modelFilter = ref('')
const moduleFilter = ref('')
const statusFilter = ref<ResultStatus | ''>('')
const search = ref('')
const compareModels = ref<string[]>([])
const exportBusy = ref(false)
const exportError = ref('')
let downloadController: AbortController | undefined
const sourceId = computed(() => {
  const source = run.value?.rerun_of
  return (typeof source === 'string' ? source : source?.id) || run.value?.config.source_run_id || ''
})
const runError = computed(() => {
  const row = run.value
  return row && 'error' in row && typeof row.error === 'string' ? errorMessage(new Error(row.error)) : ''
})
const modules = computed(() => [...new Set([
  ...(props.catalog?.cases.filter(c => run.value?.config.case_ids.includes(c.id)).map(c => c.module) ?? []),
  ...(run.value?.results.map(r => r.module) ?? []),
])])
const moduleName = (id: string) => props.catalog?.modules.find(m => m.id === id)?.name || id
const caseName = (id: string) => props.catalog?.cases.find(c => c.id === id)?.title || run.value?.results.find(r => r.case_id === id)?.title || id
const comparison = computed(() => categoryComparison(run.value?.results || [], compareModels.value, modules.value, run.value?.config.reasoning_effort))
const retryProgress = computed(() => live.value ? run.value?.retry_progress : undefined)
const progress = computed(() => {
  const current = retryProgress.value ?? run.value
  return current && current.total > 0 ? Math.min(100, Math.floor(current.completed * 100 / current.total)) : 0
})
const outcomes = computed(() => {
  const counts = new Map<ResultStatus, number>()
  for (const item of run.value?.results ?? []) {
    const key = displayStatus(item)
    counts.set(key, (counts.get(key) || 0) + 1)
  }
  return (['truncated', 'error', 'failed', 'review', 'unsupported', 'cancelled', 'passed', 'observed'] as const)
    .filter(key => counts.has(key)).map(key => ({ key, count: counts.get(key)! }))
})
const failedRequest = computed(() => run.value?.results.find(row => displayStatus(row) === 'error'))
// 数字只是入口提示；最终补测组合、上限和修订号均以服务器试算为准。
const retryable = computed(() => run.value ? Math.max(0, run.value.total - run.value.results.filter(r => displayStatus(r) !== 'error').length) : 0)
const filtered = computed(() => {
  const query = search.value.trim().toLowerCase()
  return (run.value?.results || []).filter(r => (!modelFilter.value || r.model === modelFilter.value)
    && (!moduleFilter.value || r.module === moduleFilter.value) && (!statusFilter.value || displayStatus(r) === statusFilter.value)
    && `${r.title} ${r.model} ${r.case_id}`.toLowerCase().includes(query))
})
function clearFilters() { search.value = modelFilter.value = moduleFilter.value = ''; statusFilter.value = '' }
async function locate(id: string) {
  if (!filtered.value.some(row => row.id === id)) clearFilters()
  await nextTick()
  const target = document.getElementById(`result-${id}`)
  if (!(target instanceof HTMLDetailsElement)) return
  target.open = true
  target.querySelector('summary')?.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'start' })
}
function retest(result: TestResult) {
  if (run.value && !live.value && !busy.value) emit('retest', retestDraft(run.value, result))
}
async function reviewed() {
  const id = props.id
  await refresh()
  if (props.id === id && run.value) emit('notify', error.value ? '人工评分已保存，请刷新报告。' : '人工评分已保存，报告已更新。')
}

const titles = { cancel: '取消当前测试？', rescore: '确认离线重新判分？', retry: '确认补测失败项？', rerun: '确认整份重测？' }
type Action = keyof typeof titles
const action = ref<Action | null>(null)
const preparing = ref(false)
const busy = ref(false)
const stale = ref(false)
const actionError = ref('')
const rescore = shallowRef<RescorePreview | null>(null)
const launch = shallowRef<Awaited<ReturnType<typeof previewLaunch>> | null>(null)
const estimate = computed(() => launch.value?.estimate)
const rerun = computed(() => launch.value?.rerun)
const retrying = computed(() => launch.value?.retrying)
const configuration = computed(() => rerun.value?.config ?? run.value?.config)
const profile = computed(() => {
  if (estimate.value?.profile) return estimate.value.profile
  const saved = props.profiles?.find(p => p.id === configuration.value?.profile_id)
  return {
    name: rerun.value?.profile_name || saved?.name || run.value?.profile_name,
    protocol: rerun.value?.protocol || saved?.protocol || run.value?.protocol,
    base_url: rerun.value?.endpoint || saved?.base_url,
  }
})
const judgeProfile = computed(() => estimate.value?.judge_profile ?? props.profiles?.find(p => p.id === configuration.value?.judge?.profile_id))
const caseLimits = computed(() => Object.entries(estimate.value?.case_limits ?? {}))
const hasWatermark = computed(() => caseLimits.value.some(([id]) => id === 'svg.pelican'))
const previewValid = computed(() => {
  if (!action.value || !run.value || preparing.value || stale.value || busy.value) return false
  if (action.value === 'cancel') return live.value
  if (live.value) return false
  if (action.value === 'rescore') return !!rescore.value?.eligible
  return !!launch.value
})
let generation = 0
function closeDialog() {
  generation++
  action.value = null
  preparing.value = busy.value = stale.value = false
  actionError.value = ''
  rescore.value = null
  launch.value = null
}
async function prepare(kind: Action) {
  if (!run.value || busy.value || preparing.value || (kind === 'cancel') !== live.value) return
  closeDialog()
  action.value = kind
  if (kind === 'cancel') return
  const own = generation
  preparing.value = true
  try {
    if (kind === 'rescore') {
      const snapshot = await api.rescorePreview(props.id)
      if (generation === own) rescore.value = snapshot
      return
    }
    const snapshot = await previewLaunch(props.id, kind)
    if (generation === own) launch.value = snapshot
  } catch (e) {
    if (generation === own) { stale.value = true; actionError.value = errorMessage(e) }
  } finally { if (generation === own) preparing.value = false }
}
async function confirm() {
  if (!previewValid.value) return
  const own = generation
  busy.value = true
  actionError.value = ''
  try {
    let message = ''
    if (action.value === 'rerun' && launch.value) {
      const response = await launch.value.submit()
      if (generation !== own) return
      closeDialog()
      emit('started', response.id)
      return
    } else if (action.value === 'retry' && launch.value) {
      await launch.value.submit()
      if (generation !== own) return
      clearFilters()
      message = `已提交 ${launch.value.retrying} 项补测，原有成功结果保留。`
    } else if (action.value === 'rescore' && rescore.value) {
      const { summary } = await api.rescore(props.id, rescore.value.revision)
      message = `离线重判完成：${summary.changed} 项变化，${summary.skipped} 项跳过；未请求模型。`
    } else if (action.value === 'cancel') {
      await api.cancel(props.id)
      message = '已提交取消请求，已发出的请求仍可能计费。'
    }
    if (generation !== own) return
    closeDialog()
    emit('notify', message)
    await refresh()
  } catch (e) {
    if (generation !== own) return
    actionError.value = errorMessage(e)
    // 网络不确定时沿用本次确认标识；过期时必须重新试算，不自动提交。
    stale.value = action.value !== 'cancel' && e instanceof ApiError && e.status === 409
  } finally { if (generation === own) busy.value = false }
}

async function download(format: 'json' | 'csv') {
  if (exportBusy.value || !run.value) return
  const id = props.id
  const controller = downloadController = new AbortController()
  exportBusy.value = true
  exportError.value = ''
  try {
    const response = await fetch(api.exportUrl(id, format), { credentials: 'same-origin', cache: 'no-store',
      signal: AbortSignal.any([controller.signal, AbortSignal.timeout(60000)]) })
    if (response.status === 401 && !controller.signal.aborted) window.dispatchEvent(new Event('vault-session-expired'))
    if (!response.ok) throw new Error((await response.json().catch(() => null))?.detail || '导出失败，请重新解锁后重试。')
    const blob = await response.blob()
    if (controller.signal.aborted) return
    const url = URL.createObjectURL(blob)
    const anchor = document.createElement('a')
    anchor.href = url
    anchor.download = `model-checkup-${id.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 64)}.${format}`
    document.body.append(anchor); anchor.click(); anchor.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { if (!controller.signal.aborted) exportError.value = errorMessage(e) }
  finally { if (controller === downloadController) exportBusy.value = false }
}
function reset() {
  closeDialog()
  clearFilters()
  downloadController?.abort()
  exportError.value = ''
  exportBusy.value = false
}
watch(() => props.id, reset)
watch(() => run.value?.id, id => { compareModels.value = id ? [...run.value!.models] : [] })
watch(live, () => { if (!busy.value) closeDialog() })
onBeforeUnmount(reset)
</script>

<template>
  <section class="view report">
    <div class="report-bar">
      <button class="text-button back-link" @click="emit('back')"><ArrowLeft :size="16" />返回测试记录</button>
      <div v-if="run" class="button-row">
        <button class="text-button muted" @click="refresh()"><RefreshCw :size="14" />刷新</button>
        <button class="text-button muted" :disabled="exportBusy" @click="download('json')"><FileJson :size="15" />JSON</button>
        <button class="text-button muted" :disabled="exportBusy" @click="download('csv')"><Download :size="15" />CSV</button>
      </div>
    </div>
    <header class="page-heading">
      <div>
        <h1>检测报告 <span v-if="run" class="badge" :class="run.status">{{ runLabels[run.status] }}</span></h1>
        <p v-if="run">{{ dateTime(run.created_at) }} · {{ run.profile_name || '未记录连接' }} · {{ run.models.length }} 个模型 · {{ retryProgress ? '整份报告 ' : '' }}{{ run.completed }}/{{ run.total }} 项已返回</p>
      </div>
      <div v-if="run" class="button-row">
        <button v-if="live" class="button danger-outline" @click="prepare('cancel')"><Square :size="14" />取消测试</button>
        <template v-else>
          <button class="button" @click="prepare('rescore')"><ClipboardCheck :size="16" />离线重新判分</button>
          <button class="button" @click="emit('schedule', run.id)"><Clock3 :size="16" />设为定时测试</button>
          <button class="button" @click="prepare('rerun')"><RotateCcw :size="16" />整份重测</button>
          <button v-if="retryable" class="button primary" @click="prepare('retry')"><RefreshCw :size="16" />补测失败项（{{ retryable }}）</button>
        </template>
      </div>
    </header>
    <div v-if="error" class="alert error" role="alert"><CircleAlert :size="18" /><span>{{ error }}</span><button class="text-button" @click="refresh()">重试读取</button></div>
    <div v-if="exportError" class="alert error" role="alert">{{ exportError }}</div>
    <div v-if="loading && !run" class="panel empty-state" role="status"><LoaderCircle class="spin" :size="27" /><p>正在读取报告摘要…</p></div>
    <template v-if="run">
      <section v-if="live" class="panel progress-card" :aria-label="retryProgress ? '本轮补测进度' : '实时测试进度'">
        <div class="split-line">
          <h2 role="status"><LoaderCircle class="spin" :size="17" />{{ phase || (run.status === 'queued' ? '排队等待执行' : '任务运行中，等待结果') }}</h2>
          <span class="mono">已耗时 {{ elapsed }}</span>
        </div>
        <div class="progress-track" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100" :aria-label="retryProgress ? '本轮补测已返回比例' : '已返回比例'"><span :style="{ width: `${progress}%` }" /></div>
        <div class="split-line small muted">
          <span class="inline-icon"><WifiOff v-if="streamState === 'retrying'" :size="15" /><Radio v-else :size="15" />{{ streamState === 'connected' ? '实时更新中' : streamState === 'retrying' ? '连接中断，自动重连中' : '正在同步进度' }}</span>
          <span v-if="retryProgress">本轮补测已返回 {{ retryProgress.completed }} / {{ retryProgress.total }}</span>
          <span v-else>已返回 {{ run.completed }} / {{ run.total }}</span>
        </div>
      </section>
      <div v-if="runError || run.status === 'interrupted'" class="alert warning"><CircleAlert :size="17" />{{ runError || '运行已中断，已完成结果保留。可补测错误与未返回项。' }}</div>
      <div v-if="sourceId" class="source-note">
        <span>{{ run.source_result_id || run.config.source_result_id ? '单题重测' : '整份重测' }} · 来源报告</span>
        <button class="text-button mono" @click="emit('openRun', sourceId)">{{ sourceId }}</button>
      </div>
      <p v-if="run.rescored_at" class="source-note"><ClipboardCheck :size="15" />{{ dateTime(run.rescored_at) }} · 已使用 {{ run.scoring_version }} 离线重判，原始回答未变化。</p>
      <ReportSummary :run="run" @locate="locate" @retest="retest" />
      <details v-if="run.models.length > 1" class="panel comparison-panel">
        <summary>分类结果 · 模型对比 <span>只计算同条件的共同计分题</span></summary>
        <div class="comparison-models">
          <span class="small muted">参与对比</span>
          <label v-for="model in run.models" :key="model" class="compare-chip" :class="{ selected: compareModels.includes(model) }">
            <input v-model="compareModels" type="checkbox" :value="model" /><span class="mono">{{ model }}</span>
          </label>
        </div>
        <div class="table-wrap" role="region" aria-label="分类对比" tabindex="0">
          <table class="comparison-table">
            <thead><tr><th scope="col">分类</th><th v-for="model in compareModels" :key="model" scope="col" class="model-column">{{ model }}</th><th scope="col">计入范围</th></tr></thead>
            <tbody>
              <tr v-for="row in comparison" :key="row.module">
                <th scope="row">{{ moduleName(row.module) }}</th>
                <td v-for="item in row.models" :key="item.model">
                  <div v-if="item.score !== null" class="score-cell"><strong>{{ number(item.score, 1) }}</strong><span class="score-track"><span :style="{ width: `${item.score}%` }" /></span></div>
                  <div v-else class="comparison-conclusion"><strong>{{ item.outcome.title }}</strong><small>{{ item.outcome.detail }}</small></div>
                </td>
                <td>{{ row.kind === 'observation' ? `${row.resultCount} 项观测` : `${row.commonCases} / ${row.availableCases} 共同题` }}<small v-for="text in row.excluded" :key="text" class="cell-sub">{{ text }}</small></td>
              </tr>
            </tbody>
          </table>
        </div>
        <div class="panel-footer small muted">先按题平均各次有效分，再计算共同题均分。不将截断、缺测、请求错误或观测项记作零分。</div>
      </details>
      <section class="panel results-panel">
        <div class="panel-heading">
          <h2>逐题结果 <span class="count">{{ filtered.length }} / {{ run.results.length }}</span></h2>
          <span class="small muted">展开读取回答、尝试与评审依据</span>
        </div>
        <div v-if="outcomes.length" class="outcomes" aria-label="按结果类型筛选">
          <button v-for="item in outcomes" :key="item.key" class="badge" :class="item.key" :aria-pressed="statusFilter === item.key" @click="statusFilter = statusFilter === item.key ? '' : item.key">{{ item.key === 'review' ? '人工评审' : resultLabels[item.key] }} {{ item.count }}</button>
        </div>
        <div class="results-filters">
          <div class="search-input"><Search :size="16" /><input v-model="search" type="search" aria-label="搜索题目或模型" placeholder="搜索题目或模型…" /></div>
          <select v-model="modelFilter" aria-label="按模型筛选结果"><option value="">全部模型</option><option v-for="model in run.models" :key="model" :value="model">{{ model }}</option></select>
          <select v-model="moduleFilter" aria-label="按分类筛选结果"><option value="">全部分类</option><option v-for="module in modules" :key="module" :value="module">{{ moduleName(module) }}</option></select>
          <select v-model="statusFilter" aria-label="按状态筛选结果"><option value="">全部状态</option><option v-for="(label, status) in resultLabels" :key="status" :value="status">{{ status === 'review' ? '人工评审' : label }}</option></select>
        </div>
        <ResultItem v-for="result in filtered" :key="result.id" :result="result" :run-id="run.id" :config="run.config" :live="live" :module-name="moduleName(result.module)" @reviewed="reviewed" @retest="retest" />
        <div v-if="!filtered.length" class="empty-state compact">
          <LoaderCircle v-if="!run.results.length && live" :size="24" class="spin" /><Search v-else :size="24" />
          <h3>{{ !run.results.length ? live ? '等待第一项结果' : '本次没有返回结果' : '没有匹配的结果' }}</h3>
          <button v-if="search || modelFilter || moduleFilter || statusFilter" class="text-button" @click="clearFilters">清除筛选</button>
        </div>
      </section>
      <details class="panel run-config">
        <summary>本次运行配置与版本</summary>
        <dl class="summary-list">
          <div><dt>记录 / 协议</dt><dd class="mono">{{ run.id }} · {{ run.protocol || '未记录' }}</dd></div>
          <div><dt>题包 / 评分版本</dt><dd>{{ run.pack_version || '未记录' }} · {{ run.scoring_version || '未记录' }}</dd></div>
          <div v-if="modules.includes('fingerprint')"><dt>指纹数据版本</dt><dd class="mono">{{ run.fingerprint_version || '未记录' }}</dd></div>
          <div><dt>每题重复 / 并发</dt><dd>{{ run.config.repeats }} / {{ run.config.concurrency }}</dd></div>
          <div><dt>通用上限 / 上下文规模</dt><dd>{{ number(run.config.max_output_tokens) }} / {{ number(run.config.context_size) }} tokens</dd></div>
          <div v-if="run.config.case_ids.includes('svg.pelican')"><dt>鹈鹕动画输出上限</dt><dd>{{ number(run.config.case_output_limits?.['svg.pelican'] ?? 8192) }} tokens</dd></div>
          <div><dt>裁判模型</dt><dd>{{ run.config.judge?.model || '未启用' }}</dd></div>
          <div v-if="run.config.watermark_code"><dt>鹈鹕校验码</dt><dd class="mono">{{ run.config.watermark_code }}（{{ run.config.watermark?.mode === 'custom' ? '自定义' : '随机生成' }}）</dd></div>
          <div v-for="(effort, model) in run.config.reasoning_effort || {}" :key="model"><dt>推理档位</dt><dd>{{ model }} · {{ effort }}</dd></div>
          <div v-for="(entry, index) in run.retry_history" :key="index"><dt>第 {{ index + 1 }} 次补测</dt><dd>{{ dateTime(entry.at) }} · {{ entry.items }} 项 · {{ entry.protocol }}</dd></div>
        </dl>
      </details>
      <p class="page-footnote">结果仅反映本次测试表现，不是 IQ 或模型身份保证。导出含模型回答及评审，分享前请核对敏感信息。</p>
    </template>

    <ModalDialog v-if="action && run" :key="action" :title="titles[action]" :wide="action !== 'cancel'" :busy="busy" @close="closeDialog">
      <p v-if="preparing" class="inline-icon" role="status"><LoaderCircle :size="16" class="spin" />正在读取预览，不会请求模型…</p>
      <p v-else-if="action === 'cancel'">停止后续调度，保留已完成结果。已经发送的请求可能仍会计费。</p>
      <template v-else-if="rescore">
        <p>仅用已保存的回答、题面和参考答案，按 <strong>{{ rescore.scoring_version }}</strong> 重判。<strong>不请求模型，不产生费用。</strong>原报告会更新评分并追加审计，原始回答不变。</p>
        <div class="run-stats"><div><span>可重判</span><strong>{{ rescore.eligible }}</strong></div><div><span>预计变化</span><strong>{{ rescore.changed }}</strong></div><div><span>跳过</span><strong>{{ rescore.skipped }}</strong></div></div>
        <p class="small muted">人工、指纹、测速、裁判、作品、专用检测、错误、取消、不支持及截断或工具闭环失败的项目保留原记录。</p>
        <details class="nested-details">
          <summary>查看逐项处理与跳过原因</summary>
          <div class="table-wrap" role="region" aria-label="离线重判预览" tabindex="0">
            <table><thead><tr><th>题目 / 模型</th><th>处理</th><th>预览结果</th></tr></thead>
              <tbody><tr v-for="item in rescore.items" :key="item.id">
                <td>{{ item.title }}<span class="cell-sub mono">{{ item.model }}</span></td>
                <td>{{ item.action === 'skip' ? '跳过' : item.changed ? '将变化' : '重判，结果不变' }}</td>
                <td v-if="item.action === 'skip'" class="muted">{{ item.reason }}</td>
                <td v-else>{{ resultLabels[item.old_status] }} · {{ number(item.old_score, 1) }} → {{ item.new_status ? resultLabels[item.new_status] : '—' }} · {{ number(item.new_score, 1) }}<span class="cell-sub">{{ item.new_reason }}</span></td>
              </tr></tbody>
            </table>
          </div>
        </details>
      </template>
      <template v-else-if="estimate && configuration">
        <p v-if="rerun">按原配置和当前题库重新请求 <strong>{{ configuration.models.length }} 个模型 × {{ configuration.case_ids.length }} 道题 × {{ configuration.repeats }} 次</strong>。新建独立报告，不覆盖原记录。</p>
        <p v-else>仅补测 <strong>{{ retrying }} 项</strong>请求错误或未返回的组合。在原报告中更新结果，保留历史错误；不重发已完成或截断的回答。</p>
        <dl class="cost-grid">
          <div><dt>基础请求</dt><dd>{{ number(estimate.requests) }} 次</dd></div>
          <div><dt>最多请求</dt><dd>{{ number(estimate.worst_requests) }} 次</dd></div>
          <div><dt>最坏总输出</dt><dd>{{ estimate.worst_output_tokens == null ? '上限未知' : `${number(estimate.worst_output_tokens)} tokens` }}</dd></div>
        </dl>
        <p class="cost-warning">会请求上游服务，可能产生费用。{{ estimate.worst_output_tokens === null ? '包含未设置输出上限的探测，无法估算全部输出额度。' : '额度不是实际用量，费用以服务商账单为准。' }}</p>
        <dl class="confirmation">
          <div><dt>连接 / 协议</dt><dd>{{ profile.name || '未记录' }} · {{ profile.protocol || '未记录' }}<span class="cell-sub mono">{{ profile.base_url }}</span></dd></div>
          <div v-if="configuration.judge || judgeProfile"><dt>裁判连接 / 协议</dt><dd>{{ judgeProfile?.name || '未记录' }} · {{ judgeProfile?.protocol || '未记录' }}<span class="cell-sub mono">{{ judgeProfile?.base_url }}</span></dd></div>
          <div><dt>原模型与档位</dt><dd><span v-for="model in configuration.models" :key="model" class="model">{{ model }} · {{ configuration.reasoning_effort && Object.hasOwn(configuration.reasoning_effort, model) ? configuration.reasoning_effort[model] : '默认（不指定）' }}</span></dd></div>
          <div v-if="caseLimits.length"><dt>各题单次输出上限</dt><dd><span v-for="[id, cap] in caseLimits" :key="id" class="model">{{ caseName(id) }} · {{ number(cap) }} tokens</span></dd></div>
          <div v-if="hasWatermark"><dt>校验码</dt><dd>{{ !rerun && configuration.watermark_code ? '沿用原报告校验码' : configuration.watermark?.mode === 'custom' ? '自定义' : '重新随机生成' }}</dd></div>
          <div v-if="rerun"><dt>题包 / 指纹库</dt><dd>{{ rerun.pack_version }} / {{ rerun.fingerprint_version || '未使用' }}</dd></div>
        </dl>
        <details v-if="estimate.warnings.length" class="nested-details"><summary>费用与请求说明</summary><ul class="warnings"><li v-for="warning in estimate.warnings" :key="warning">{{ warning }}</li></ul></details>
      </template>
      <div v-if="actionError" class="alert error" role="alert"><CircleAlert :size="17" /><span>{{ actionError }}</span></div>
      <p v-if="stale && action === 'retry'" class="small muted">不能还原原条件时，请单独新建测试或整份重测，不向原报告混写结果。</p>
      <template #footer>
        <button class="button" :disabled="busy" @click="closeDialog">{{ action === 'cancel' ? '继续测试' : '取消' }}</button>
        <template v-if="stale">
          <button v-if="action === 'retry' && failedRequest" class="button" @click="retest(failedRequest)">新建单题测试</button>
          <button v-if="action === 'retry'" class="button" @click="prepare('rerun')">预览整份重测</button>
          <button class="button primary" @click="prepare(action)">重新预览</button>
        </template>
        <button v-else class="button" :class="action === 'cancel' ? 'danger' : 'primary'" :disabled="!previewValid" @click="confirm">
          <LoaderCircle v-if="busy || preparing" :size="16" class="spin" />
          {{ action === 'cancel' ? '确认取消测试' : action === 'rescore' ? '确认离线重判' : action === 'retry' ? '确认费用并补测' : '确认费用并整份重测' }}
        </button>
      </template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.report { overflow-wrap: anywhere; }
.report-bar, .source-note, .progress-card h2, .outcomes { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; }
.report-bar { justify-content: space-between; margin-bottom: 10px; }
.report-bar .back-link { margin: 0; }
.page-heading { align-items: center; flex-wrap: wrap; gap: 12px; }
.page-heading h1 { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.page-heading > *, .progress-card h2, .alert > span { min-width: 0; }
.source-note { color: var(--muted); margin-bottom: 12px; font-size: calc(12px * var(--font-scale)); }
.source-note .text-button { max-width: 100%; white-space: normal; }
.progress-card { margin-bottom: var(--content-gap, 20px); background: linear-gradient(110deg, var(--primary-soft), var(--surface) 70%); }
.progress-card .split-line, .panel-heading, .report .alert { flex-wrap: wrap; }
.progress-card .small, .progress-card .mono { font-size: calc(12px * var(--font-scale)); }
.outcomes { gap: 8px; padding: 12px var(--panel-pad, 20px) 0; }
.outcomes button { min-height: 32px; border: 1px solid transparent; padding-inline: 11px; }
.outcomes button:hover, .outcomes button[aria-pressed="true"] { border-color: currentColor; }
.outcomes button[aria-pressed="true"] { box-shadow: inset 0 0 0 1px currentColor; }
@media (pointer: coarse) { .outcomes button { min-height: 40px; } }
.results-filters { flex-wrap: wrap; }
.results-filters .search-input { flex: 2 1 200px; min-width: 0; }
.results-filters select { flex: 1 1 110px; min-width: 0; max-width: 100%; font-size: calc(12px * var(--font-scale)); }
.comparison-panel > summary { padding: 16px var(--panel-pad, 20px); font-weight: 600; font-size: calc(14px * var(--font-scale)); }
.comparison-panel > summary span { font-size: calc(12px * var(--font-scale)); font-weight: 400; color: var(--muted); margin-left: 6px; }
.compare-chip { min-width: 0; max-width: 100%; }
.compare-chip span { min-width: 0; }
.comparison-table td { white-space: normal; min-width: 134px; max-width: 290px; }
.run-config dd, .confirmation dd { overflow-wrap: anywhere; margin: 0; min-width: 0; }
.confirmation { display: grid; margin: 14px 0; }
.confirmation > div { display: grid; grid-template-columns: minmax(115px, .35fr) minmax(0, 1fr); gap: 12px; border-bottom: 1px solid var(--border); padding: 10px 0; }
.confirmation dt, .cost-grid dt { color: var(--muted); font-size: calc(12px * var(--font-scale)); }
.model { display: block; }
.cost-warning { color: var(--warning); }
.cost-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)) minmax(0, 1.5fr); gap: 10px; margin: 14px 0; padding: 16px; border-radius: var(--radius-sm, 10px); background: var(--surface-subtle); }
.cost-grid dd { margin: 4px 0 0; font-size: calc(16px * var(--font-scale)); font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.warnings { margin: 8px 0; padding-left: 20px; line-height: 1.7; }
@media (max-width: 620px) {
  .page-heading .button-row { width: 100%; }
  .page-heading .button { flex: 1 0 auto; white-space: nowrap; padding-inline: 7px; }
  .confirmation > div { grid-template-columns: minmax(0, 1fr); gap: 4px; }
  .cost-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .cost-grid > div:last-child { grid-column: 1 / -1; }
  .results-filters .search-input { flex-basis: 100%; }
  .run-config .summary-list > div { display: grid; gap: 4px; }
  .run-config .summary-list dd { text-align: left; }
}
</style>

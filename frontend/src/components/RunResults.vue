<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, CheckCheck, CircleAlert, Clock3, Download, FileJson, LoaderCircle, Radio, RefreshCw, RotateCcw, Search, Square, ClipboardCheck, WifiOff } from 'lucide-vue-next'
import type { Catalog, Profile, RerunPreview, RescorePreview, ResultStatus, RunDetail } from '../types'
import { api } from '../api'
import { categoryComparison, dateTime, errorMessage, isLive, number, resultLabels, runLabels } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ResultItem from './ResultItem.vue'
import ReportSummary from './ReportSummary.vue'
const props = defineProps<{ id: string; catalog: Catalog | null; profiles?: Profile[] }>()
const emit = defineEmits<{ back: []; notify: [message: string]; schedule: [id: string]; started: [id: string]; openRun: [id: string] }>()
const run = ref<RunDetail | null>(null)
const loading = ref(true)
const error = ref('')
const cancelOpen = ref(false)
const cancelling = ref(false)
const streamState = ref<'connecting' | 'connected' | 'retrying' | 'closed'>('closed')
const modelFilter = ref('')
const moduleFilter = ref('')
const statusFilter = ref('')
const search = ref('')
const compareModels = ref<string[]>([])
const exportBusy = ref(false)
const retryOpen = ref(false)
const retrying = ref(false)
const rerunPreview = ref<RerunPreview | null>(null)
const rerunLoading = ref(false)
const rerunStarting = ref(false)
const rerunError = ref('')
let rerunGeneration = 0
const rerunTaskCount = computed(() => { const config = rerunPreview.value?.config; return config ? config.models.length * config.case_ids.length * config.repeats : 0 })
const rerunEfforts = computed(() => rerunPreview.value?.config.reasoning_effort || {})
const rerunWatermarkLabel = computed(() => { const watermark = rerunPreview.value?.config.watermark; return watermark?.mode === 'custom' ? `自定义${watermark.value ? `（${watermark.value}）` : ''}` : '每次随机生成' })
const rerunHasWatermark = computed(() => !!rerunPreview.value?.config.case_ids.some(id => props.catalog?.cases.find(c => c.id === id)?.watermark))
function rerunSourceId(value: RunDetail['rerun_of']) { return typeof value === 'string' ? value : value?.id || '' }
function closeRerunDialog() { rerunGeneration++; rerunPreview.value = null; rerunLoading.value = false; rerunStarting.value = false; rerunError.value = '' }
async function prepareRerun() {
  if (rerunLoading.value || !run.value || isLive(run.value.status)) return
  const own = ++rerunGeneration; rerunLoading.value = true; rerunError.value = ''; rerunPreview.value = null
  try {
    const preview = await api.rerunPreview(props.id)
    if (own !== rerunGeneration || disposed || !run.value || isLive(run.value.status)) return
    rerunPreview.value = preview
  } catch (e) { if (own === rerunGeneration && !disposed) rerunError.value = errorMessage(e) }
  finally { if (own === rerunGeneration && !disposed) rerunLoading.value = false }
}
async function startRerun() {
  const snapshot = rerunPreview.value
  if (!snapshot || rerunStarting.value || isLive(run.value?.status || 'completed')) return
  const own = rerunGeneration; rerunStarting.value = true; rerunError.value = ''
  try { const result = await api.rerun(props.id, snapshot.revision); if (own !== rerunGeneration || disposed) return; closeRerunDialog(); emit('started', result.id) }
  catch (e) { if (own === rerunGeneration && !disposed) rerunError.value = errorMessage(e) }
  finally { if (own === rerunGeneration && !disposed) rerunStarting.value = false }
}
const rescorePreview = ref<RescorePreview | null>(null)
const rescoreLoading = ref(false)
const rescoreApplying = ref(false)
const rescoreError = ref('')
let rescoreGeneration = 0
function closeRescoreDialog() { rescoreGeneration++; rescorePreview.value = null; rescoreLoading.value = false; rescoreApplying.value = false; rescoreError.value = '' }
async function prepareRescore() {
  if (rescoreLoading.value || !run.value || isLive(run.value.status)) return
  const own = ++rescoreGeneration; rescoreLoading.value = true; rescoreError.value = ''; rescorePreview.value = null
  try {
    const preview = await api.rescorePreview(props.id)
    if (own !== rescoreGeneration || disposed || !run.value || isLive(run.value.status)) return
    rescorePreview.value = preview
  } catch (e) { if (own === rescoreGeneration && !disposed) rescoreError.value = errorMessage(e) }
  finally { if (own === rescoreGeneration && !disposed) rescoreLoading.value = false }
}
async function applyRescore() {
  const snapshot = rescorePreview.value
  if (!snapshot || rescoreApplying.value || !snapshot.eligible) return
  const own = rescoreGeneration; rescoreApplying.value = true; rescoreError.value = ''
  try {
    const result = await api.rescore(props.id, snapshot.revision)
    if (own !== rescoreGeneration || disposed) return
    run.value = result.run
    closeRescoreDialog()
    emit('notify', `离线重判完成：${result.summary.eligible} 项可判，${result.summary.changed} 项结果变化，${result.summary.skipped} 项跳过；未请求模型。`)
  } catch (e) { if (own === rescoreGeneration && !disposed) rescoreError.value = errorMessage(e) }
  finally { if (own === rescoreGeneration && !disposed) rescoreApplying.value = false }
}
let source: EventSource | null = null
let generation = 0
let fetching = false
let queued = false
let disposed = false
const modules = computed(() => [...new Set([...(props.catalog?.cases.filter(c => run.value?.config.case_ids.includes(c.id)).map(c => c.module) || []), ...(run.value?.results.map(r => r.module) || [])])])
const moduleName = (id: string) => props.catalog?.modules.find(m => m.id === id)?.name || id
const comparison = computed(() => categoryComparison(run.value?.results || [], compareModels.value, modules.value))
const progress = computed(() => run.value?.total ? Math.min(100, Math.round(run.value.completed / run.value.total * 100)) : 0)
const counts = computed(() => ({ errors: run.value?.results.filter(r => r.status === 'error').length || 0, reviews: run.value?.results.filter(r => !['fingerprint', 'speed'].includes(r.module) && r.status === 'review' && r.score === null).length || 0, unsupported: run.value?.results.filter(r => r.status === 'unsupported').length || 0 }))
// 需要补测：请求失败的项目 + 取消/中断时还没返回的项目；已成功的项目跳过
const retryable = computed(() => run.value ? Math.max(0, run.value.total - run.value.results.filter(r => r.status !== 'error').length) : 0)
const retryErrors = computed(() => run.value?.results.filter(r => r.status === 'error').length || 0)
const filtered = computed(() => (run.value?.results || []).filter(r => (!modelFilter.value || r.model === modelFilter.value) && (!moduleFilter.value || r.module === moduleFilter.value) && (!statusFilter.value || r.status === statusFilter.value) && `${r.title} ${r.model}`.toLowerCase().includes(search.value.trim().toLowerCase())))
function closeStream() { source?.close(); source = null; streamState.value = 'closed' }
function connect() {
  closeStream()
  if (!run.value || !isLive(run.value.status) || disposed) return
  streamState.value = 'connecting'
  source = api.events(props.id)
  source.onopen = () => { streamState.value = 'connected'; void refresh() }
  source.onerror = () => { streamState.value = 'retrying' }
  source.onmessage = event => {
    try {
      const data = JSON.parse(event.data) as { type?: string }
      if (data.type === 'update' || data.type === 'done') void refresh()
      if (data.type === 'done') closeStream()
    } catch { streamState.value = 'retrying' }
  }
}
async function refresh() {
  if (fetching) { queued = true; return }
  fetching = true
  const own = generation
  try {
    const data = await api.run(props.id)
    if (disposed || own !== generation) return
    if (!run.value) compareModels.value = [...data.models]
    run.value = data; error.value = ''
    if (!isLive(data.status)) closeStream()
    else if (!source) connect()
  } catch (e) { if (!disposed && own === generation) error.value = errorMessage(e) }
  finally {
    fetching = false
    if (!disposed && own === generation) loading.value = false
    if (queued && !disposed) { queued = false; void refresh() }
  }
}
watch(() => props.id, () => {
  generation++; closeRerunDialog(); closeRescoreDialog(); closeStream(); run.value = null; loading.value = true; modelFilter.value = ''; moduleFilter.value = ''; statusFilter.value = ''
  void refresh()
}, { immediate: true })
async function reviewed() { await refresh(); emit('notify', '人工评分已保存，对比分数已更新。') }
async function cancel() {
  if (cancelling.value) return
  cancelling.value = true; error.value = ''
  try { await api.cancel(props.id); cancelOpen.value = false; await refresh(); emit('notify', '取消请求已提交，已产生的费用不会退回。') }
  catch (e) { error.value = errorMessage(e) }
  finally { cancelling.value = false }
}
async function retry() {
  if (retrying.value) return
  retrying.value = true; error.value = ''
  try {
    const response = await api.retry(props.id)
    retryOpen.value = false
    statusFilter.value = ''
    await refresh()
    emit('notify', `已开始重试 ${response.retrying} 个项目，成功的项目不会重复请求。`)
  } catch (e) { error.value = errorMessage(e) }
  finally { retrying.value = false }
}
async function download(format: 'json' | 'csv') {
  exportBusy.value = true; error.value = ''
  try {
    const response = await fetch(api.exportUrl(props.id, format), { credentials: 'same-origin', cache: 'no-store' })
    if (!response.ok) { const body = await response.json().catch(() => null); throw new Error(body?.detail || '导出失败，请重新解锁后重试。') }
    const url = URL.createObjectURL(await response.blob())
    const anchor = document.createElement('a'); anchor.href = url; anchor.download = `model-checkup-${props.id.replace(/[^a-zA-Z0-9_-]/g, '').slice(0, 64)}.${format}`
    document.body.append(anchor); anchor.click(); anchor.remove(); setTimeout(() => URL.revokeObjectURL(url), 1000)
  } catch (e) { error.value = errorMessage(e) }
  finally { exportBusy.value = false }
}
onBeforeUnmount(() => { disposed = true; generation++; closeRerunDialog(); closeRescoreDialog(); closeStream() })
</script>

<template>
  <section class="view">
    <button class="text-button back-link" @click="emit('back')"><ArrowLeft :size="16" />返回测试记录</button>
    <header class="page-heading"><div><span class="eyebrow">EVALUATION REPORT</span><h1>检测结果 <span v-if="run" class="badge" :class="run.status">{{ runLabels[run.status] }}</span></h1><p v-if="run">{{ dateTime(run.created_at) }}<span class="dot-separator">·</span>{{ run.models.length }} 个模型<span class="dot-separator">·</span>记录 <span class="mono">{{ run.id.slice(0, 12) }}</span></p></div><div class="button-row"><button class="button" :disabled="exportBusy || !run" @click="download('json')"><FileJson :size="16" />JSON</button><button class="button" :disabled="exportBusy || !run" @click="download('csv')"><Download :size="16" />CSV</button><button v-if="run && !isLive(run.status)" class="button" :disabled="rescoreLoading" title="只使用已保存回答，不请求模型" @click="prepareRescore"><LoaderCircle v-if="rescoreLoading" :size="16" class="spin" /><ClipboardCheck v-else :size="16" />{{ rescoreLoading ? '正在预览…' : '离线重新判分' }}</button><button v-if="run && !isLive(run.status)" class="button" :disabled="rerunLoading" @click="prepareRerun"><LoaderCircle v-if="rerunLoading" :size="16" class="spin" /><RotateCcw v-else :size="16" />{{ rerunLoading ? '正在预估…' : '整份重测' }}</button><button v-if="run && !isLive(run.status)" class="button" @click="emit('schedule', run.id)"><Clock3 :size="16" />设为定时测试</button><button v-if="run && !isLive(run.status) && retryable" class="button primary" @click="error = ''; retryOpen = true"><RotateCcw :size="16" />重试失败项（{{ retryable }}）</button><button v-if="run && isLive(run.status)" class="button danger-outline" @click="cancelOpen = true"><Square :size="14" />取消测试</button></div></header>
    <div v-if="error && !cancelOpen && !retryOpen" class="alert error" role="alert"><CircleAlert :size="18" /><span>{{ error }}</span><button class="text-button" @click="refresh">重试</button></div>
    <div v-if="run && rerunSourceId(run.rerun_of)" class="alert warning rerun-origin"><span>此报告由整份重测生成，来源报告：</span><button class="text-button mono" @click="emit('openRun', rerunSourceId(run.rerun_of))">{{ rerunSourceId(run.rerun_of) }}</button></div>
    <div v-if="run?.rescored_at" class="alert success"><ClipboardCheck :size="17" /><span>此报告已于 {{ dateTime(run.rescored_at) }} 使用 {{ run.scoring_version }} 离线重判；原始回答未改变。</span></div>
    <div v-if="rescoreError && !rescorePreview" class="alert error" role="alert"><CircleAlert :size="17" /><span>{{ rescoreError }}</span><button class="text-button" @click="rescoreError = ''">关闭</button></div>
    <div v-if="rerunError && !rerunPreview" class="alert error" role="alert"><CircleAlert :size="17" /><span>{{ rerunError }}</span><button class="text-button" @click="rerunError = ''">关闭</button></div>
    <div v-if="loading && !run" class="panel empty-state"><LoaderCircle class="spin" :size="27" /><p>正在读取检测记录…</p></div>
    <template v-if="run">
      <ReportSummary :run="run" />
      <div v-if="isLive(run.status)" class="result-overview"><section class="panel progress-card"><div class="split-line"><h2>{{ isLive(run.status) ? '测试正在进行' : runLabels[run.status] }}</h2><span class="mono">{{ run.completed }} / {{ run.total }}</span></div><div class="progress-track" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100" aria-label="测试完成进度"><span :style="{ width: `${progress}%` }" /></div><div class="split-line small muted"><span v-if="isLive(run.status)" class="inline-icon"><WifiOff v-if="streamState === 'retrying'" :size="14" /><Radio v-else :size="14" />{{ streamState === 'connected' ? '实时连接已建立' : streamState === 'retrying' ? '连接中断，自动重连中' : '正在连接实时更新' }}</span><span v-else>已完成的结果与评审可随时导出</span><button class="text-button" @click="refresh(); isLive(run.status) && connect()"><RefreshCw :size="13" />刷新</button></div></section><div class="panel count-card"><CheckCheck :size="19" /><strong>{{ run.completed }}</strong><span>已返回结果</span></div><div class="panel count-card"><CircleAlert :size="19" /><strong>{{ counts.errors }}</strong><span>请求错误</span></div><div class="panel count-card"><ClipboardCheck :size="19" /><strong>{{ counts.reviews }}</strong><span>待人工评审</span></div></div>
      <div v-if="run.status === 'interrupted'" class="alert warning">运行已中断（例如伴随服务重启）。已完成结果仍保留，可点「重试失败项」补测没完成的项目。</div>
      <section v-if="run.models.length > 1" class="panel comparison-panel"><div class="panel-heading"><div><h2>分类结果 · 模型对比</h2><p>客观题比较共同计分项；指纹和测速直接展示观测结论，不计能力分。</p></div><span class="badge neutral">分数与观测分开</span></div><div class="comparison-models"><span class="small muted">参与对比</span><label v-for="model in run.models" :key="model" class="compare-chip" :class="{ selected: compareModels.includes(model) }"><input v-model="compareModels" type="checkbox" :value="model" /><span class="mono">{{ model }}</span></label></div><div class="table-wrap"><table class="comparison-table"><thead><tr><th>测试分类</th><th v-for="model in compareModels" :key="model" class="model-column">{{ model }}</th><th>计分 / 结果数</th></tr></thead><tbody><tr v-for="row in comparison" :key="row.module"><td class="semibold">{{ moduleName(row.module) }}</td><td v-for="item in row.models" :key="item.model"><div v-if="item.score !== null" class="score-cell"><strong>{{ number(item.score, 1) }}</strong><span class="score-track"><span :style="{ width: `${item.score}%` }" /></span></div><div v-else class="comparison-conclusion"><strong>{{ item.outcome.title }}</strong><small>{{ item.outcome.detail }}</small></div></td><td class="muted mono">{{ row.kind === 'observation' ? `${row.resultCount} 项观测结果` : `${row.commonCases} / ${row.availableCases} 共同题` }}</td></tr><tr v-if="!comparison.length"><td :colspan="compareModels.length + 2" class="empty-line">结果返回后，分类评分将在这里呈现。</td></tr></tbody></table></div><div class="panel-footer"><span class="small muted">{{ isLive(run.status) ? '运行中分数为阶段结果。' : '' }}没有共同计分题时展示各自结论，不记为 0 分。N/A（{{ counts.unsupported }}）、请求错误与取消均不计分。</span></div></section>
      <section class="panel results-panel"><div class="panel-heading"><h2>逐题结果 <span class="count">{{ run.results.length }}</span></h2><span class="small muted">展开查看回答、性能与评审</span></div><div class="results-filters"><div class="search-input"><Search :size="16" /><input v-model="search" aria-label="搜索题目或模型" placeholder="搜索题目或模型…" /></div><select v-model="modelFilter" aria-label="按模型筛选结果"><option value="">全部模型</option><option v-for="model in run.models" :key="model" :value="model">{{ model }}</option></select><select v-model="moduleFilter" aria-label="按分类筛选结果"><option value="">全部分类</option><option v-for="module in modules" :key="module" :value="module">{{ moduleName(module) }}</option></select><select v-model="statusFilter" aria-label="按状态筛选结果"><option value="">全部状态</option><option v-for="(label, status) in resultLabels" :key="status" :value="status as ResultStatus">{{ label }}</option></select></div><ResultItem v-for="result in filtered" :key="result.id" :result="result" :run-id="run.id" :module-name="moduleName(result.module)" @reviewed="reviewed" /><div v-if="!filtered.length" class="empty-state compact"><LoaderCircle v-if="!run.results.length && isLive(run.status)" :size="24" class="spin" /><Search v-else :size="24" /><h3>{{ !run.results.length && isLive(run.status) ? '等待第一条结果' : '没有匹配的结果' }}</h3><p>{{ !run.results.length && isLive(run.status) ? '结果会实时显示，无需刷新页面。' : '调整筛选条件，或查看本次测试状态。' }}</p><button v-if="search || modelFilter || moduleFilter || statusFilter" class="text-button" @click="search = ''; modelFilter = ''; moduleFilter = ''; statusFilter = ''">清除筛选</button></div></section>
      <details class="panel run-config"><summary>本次运行配置与版本</summary><dl class="summary-list"><div><dt>指纹数据版本</dt><dd class="mono">{{ run.fingerprint_version }}</dd></div><div><dt>每题重复 / 并发</dt><dd>{{ run.config.repeats }} / {{ run.config.concurrency }}</dd></div><div><dt>单次输出上限 / 上下文规模</dt><dd>{{ number(run.config.max_output_tokens) }} / {{ number(run.config.context_size) }} tokens</dd></div><div><dt>裁判模型</dt><dd>{{ run.config.judge?.model || '未启用' }}</dd></div><div v-if="run.config.watermark_code"><dt>鹈鹕校验码</dt><dd class="mono">{{ run.config.watermark_code }}（{{ run.config.watermark?.mode === 'custom' ? '自定义' : '随机生成' }}）</dd></div><div v-if="run.config.reasoning_effort && Object.keys(run.config.reasoning_effort).length"><dt>推理档位</dt><dd>{{ Object.entries(run.config.reasoning_effort).map(([m, e]) => `${m}=${e}`).join('，') }}</dd></div></dl></details>
      <p class="page-footnote">分数描述本次测试表现，不是 IQ 或模型身份保证。导出包含模型回答及评审，分享前请检查敏感内容。</p>
    </template>
    <ModalDialog v-if="rescorePreview" title="确认离线重新判分？" :busy="rescoreApplying" wide @close="closeRescoreDialog">
      <p>只使用报告中已保存的回答、题面与参考答案，按 <strong>{{ rescorePreview.scoring_version }}</strong> 重新评分。<strong>不会请求任何模型，也不会改变原始回答。</strong></p>
      <div class="run-stats"><div><span>可重判</span><strong>{{ rescorePreview.eligible }}</strong></div><div><span>预计变化</span><strong>{{ rescorePreview.changed }}</strong></div><div><span>跳过</span><strong>{{ rescorePreview.skipped }}</strong></div></div>
      <p class="small muted">人工、指纹、测速、裁判、作品、专用检测、请求错误、取消、不支持及截断或工具闭环失败的项目保留原结果。每次重判都会追加前后状态、分数、理由、时间和来源。</p>
      <details class="nested-details"><summary>查看逐项处理与跳过原因</summary><div class="table-wrap"><table><thead><tr><th>题目 / 模型</th><th>处理</th><th>预览结果</th></tr></thead><tbody><tr v-for="item in rescorePreview.items" :key="item.id"><td><strong>{{ item.title }}</strong><span class="cell-sub mono">{{ item.model }}</span></td><td><span class="badge" :class="item.action === 'skip' ? 'neutral' : item.changed ? 'review' : 'success'">{{ item.action === 'skip' ? '跳过' : item.changed ? '将变化' : '重判，结果不变' }}</span></td><td v-if="item.action === 'skip'" class="muted">{{ item.reason }}</td><td v-else>{{ resultLabels[item.old_status] }} → {{ item.new_status ? resultLabels[item.new_status] : '—' }}<span class="cell-sub">{{ item.new_reason }}</span></td></tr></tbody></table></div></details>
      <div v-if="rescoreError" class="alert error" role="alert">{{ rescoreError }}</div>
      <template #footer><button class="button" :disabled="rescoreApplying" @click="closeRescoreDialog">取消</button><button class="button primary" :disabled="rescoreApplying || !rescorePreview.eligible" @click="applyRescore"><LoaderCircle v-if="rescoreApplying" :size="16" class="spin" /><ClipboardCheck v-else :size="16" />确认离线重判 {{ rescorePreview.eligible }} 项</button></template>
    </ModalDialog>
    <ModalDialog v-if="rerunPreview" title="确认整份重测？" :busy="rerunStarting" wide @close="closeRerunDialog">
      <p>将根据此报告快照重新提交整份任务；新报告会单独保存，原报告不会被覆盖。</p>
      <dl class="confirmation-list rerun-confirmation"><div><dt>模型 / 题目 / 重复</dt><dd>{{ rerunPreview.config.models.length }} 个模型 × {{ rerunPreview.config.case_ids.length }} 道题 × {{ rerunPreview.config.repeats }} 次 = <strong>{{ rerunTaskCount }}</strong> 个任务</dd></div><div><dt>预计请求数 / 输出上限</dt><dd><strong>{{ number(rerunPreview.preview.worst_requests ?? rerunPreview.preview.requests) }}</strong> 次最坏尝试<template v-if="rerunPreview.preview.worst_requests && rerunPreview.preview.worst_requests !== rerunPreview.preview.requests">（基础请求 {{ number(rerunPreview.preview.requests) }} 次，不含补采或重试）</template> · 每项输出上限 {{ number(rerunPreview.config.max_output_tokens) }} tokens，全部任务合计上限约 {{ number(rerunPreview.preview.max_output_tokens || rerunPreview.config.max_output_tokens) }} tokens（按基础请求估算，不含重发、补采）</dd></div><div><dt>模型档位</dt><dd><span v-for="model in rerunPreview.config.models" :key="model" class="rerun-model-level"><span class="mono">{{ model }}</span>：{{ rerunEfforts[model] || "默认（不指定）" }}</span></dd></div><div v-if="rerunHasWatermark"><dt>校验码模式</dt><dd>{{ rerunWatermarkLabel }}</dd></div><div><dt>密钥 / 协议 / 地址</dt><dd>{{ rerunPreview.profile_name || "未记录" }} · {{ rerunPreview.protocol }} · <span class="mono break-word">{{ rerunPreview.endpoint }}</span></dd></div><div><dt>题包 / 指纹库版本</dt><dd class="mono break-word">{{ rerunPreview.pack_version }} / {{ rerunPreview.fingerprint_version || '未使用' }}</dd></div></dl>
      <ul v-if="rerunPreview.preview.warnings.length" class="preview-warnings"><li v-for="warning in rerunPreview.preview.warnings" :key="warning">{{ warning }}</li></ul>
      <p class="small muted">新报告会使用当前题库、指纹库和密钥配置；若配置与预估时发生变化，服务端会拒绝过期预估。已存在的来源报告仍会保留。</p>
      <div v-if="rerunError" class="alert error" role="alert"><CircleAlert :size="17" />{{ rerunError }}</div>
      <template #footer><button class="button" :disabled="rerunStarting" @click="closeRerunDialog">取消</button><button class="button primary" :disabled="rerunStarting" @click="startRerun"><LoaderCircle v-if="rerunStarting" :size="16" class="spin" /><RotateCcw v-else :size="16" />确认并开始整份重测</button></template>
    </ModalDialog>
    <ModalDialog v-if="cancelOpen" title="取消当前测试？" :busy="cancelling" @close="cancelOpen = false"><p>将停止后续调度。已经发送的请求可能仍会计费，已完成结果会保留。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div><template #footer><button class="button" :disabled="cancelling" @click="cancelOpen = false">继续测试</button><button class="button danger" :disabled="cancelling" @click="cancel"><LoaderCircle v-if="cancelling" :size="16" class="spin" />确认取消测试</button></template></ModalDialog>
    <ModalDialog v-if="retryOpen && run" title="重试失败的项目？" :busy="retrying" @close="retryOpen = false"><p>将重新请求 <strong>{{ retryable }}</strong> 个项目<template v-if="retryable > retryErrors">（其中 {{ retryErrors }} 个请求失败，{{ retryable - retryErrors }} 个上次未完成）</template>，已成功返回的项目直接保留、不再请求。</p><p class="small muted">沿用原测试的模型、题目和参数；如果已修改该密钥的地址或协议，会使用修改后的配置。新请求同样可能计费。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div><template #footer><button class="button" :disabled="retrying" @click="retryOpen = false">取消</button><button class="button primary" :disabled="retrying" @click="retry"><LoaderCircle v-if="retrying" :size="16" class="spin" /><RotateCcw v-else :size="16" />开始重试</button></template></ModalDialog>
  </section>
</template>
<style scoped>
.rerun-confirmation { display: grid; gap: 10px; margin: 14px 0; }
.rerun-confirmation > div { display: grid; grid-template-columns: minmax(130px, .36fr) minmax(0, 1fr); gap: 12px; padding: 8px 0; border-bottom: 1px solid var(--border); }
.rerun-confirmation dt { color: var(--muted); }
.rerun-confirmation dd { margin: 0; overflow-wrap: anywhere; }
.rerun-model-level { display: block; margin-bottom: 3px; }
.preview-warnings { margin: 10px 0; padding-left: 22px; color: var(--warning); }
.rerun-origin { align-items: center; }
@media (max-width: 620px) { .rerun-confirmation > div { grid-template-columns: 1fr; gap: 2px; } }
</style>

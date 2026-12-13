<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ArrowLeft, CheckCheck, CircleAlert, Download, FileJson, LoaderCircle, Radio, RefreshCw, RotateCcw, Search, Square, ClipboardCheck, WifiOff } from 'lucide-vue-next'
import type { Catalog, ResultStatus, RunDetail } from '../types'
import { api } from '../api'
import { categoryComparison, dateTime, errorMessage, isLive, number, resultLabels, runLabels } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ResultItem from './ResultItem.vue'
import ReportSummary from './ReportSummary.vue'
const props = defineProps<{ id: string; catalog: Catalog | null }>()
const emit = defineEmits<{ back: []; notify: [message: string] }>()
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
  generation++; closeStream(); run.value = null; loading.value = true; modelFilter.value = ''; moduleFilter.value = ''; statusFilter.value = ''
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
onBeforeUnmount(() => { disposed = true; generation++; closeStream() })
</script>

<template>
  <section class="view">
    <button class="text-button back-link" @click="emit('back')"><ArrowLeft :size="16" />返回测试记录</button>
    <header class="page-heading"><div><span class="eyebrow">EVALUATION REPORT</span><h1>检测结果 <span v-if="run" class="badge" :class="run.status">{{ runLabels[run.status] }}</span></h1><p v-if="run">{{ dateTime(run.created_at) }}<span class="dot-separator">·</span>{{ run.models.length }} 个模型<span class="dot-separator">·</span>记录 <span class="mono">{{ run.id.slice(0, 12) }}</span></p></div><div class="button-row"><button class="button" :disabled="exportBusy || !run" @click="download('json')"><FileJson :size="16" />JSON</button><button class="button" :disabled="exportBusy || !run" @click="download('csv')"><Download :size="16" />CSV</button><button v-if="run && !isLive(run.status) && retryable" class="button primary" @click="error = ''; retryOpen = true"><RotateCcw :size="16" />重试失败项（{{ retryable }}）</button><button v-if="run && isLive(run.status)" class="button danger-outline" @click="cancelOpen = true"><Square :size="14" />取消测试</button></div></header>
    <div v-if="error && !cancelOpen && !retryOpen" class="alert error" role="alert"><CircleAlert :size="18" /><span>{{ error }}</span><button class="text-button" @click="refresh">重试</button></div>
    <div v-if="loading && !run" class="panel empty-state"><LoaderCircle class="spin" :size="27" /><p>正在读取检测记录…</p></div>
    <template v-if="run">
      <ReportSummary :run="run" />
      <div v-if="isLive(run.status)" class="result-overview"><section class="panel progress-card"><div class="split-line"><h2>{{ isLive(run.status) ? '测试正在进行' : runLabels[run.status] }}</h2><span class="mono">{{ run.completed }} / {{ run.total }}</span></div><div class="progress-track" role="progressbar" :aria-valuenow="progress" aria-valuemin="0" aria-valuemax="100" aria-label="测试完成进度"><span :style="{ width: `${progress}%` }" /></div><div class="split-line small muted"><span v-if="isLive(run.status)" class="inline-icon"><WifiOff v-if="streamState === 'retrying'" :size="14" /><Radio v-else :size="14" />{{ streamState === 'connected' ? '实时连接已建立' : streamState === 'retrying' ? '连接中断，自动重连中' : '正在连接实时更新' }}</span><span v-else>已完成的结果与评审可随时导出</span><button class="text-button" @click="refresh(); isLive(run.status) && connect()"><RefreshCw :size="13" />刷新</button></div></section><div class="panel count-card"><CheckCheck :size="19" /><strong>{{ run.completed }}</strong><span>已返回结果</span></div><div class="panel count-card"><CircleAlert :size="19" /><strong>{{ counts.errors }}</strong><span>请求错误</span></div><div class="panel count-card"><ClipboardCheck :size="19" /><strong>{{ counts.reviews }}</strong><span>待人工评审</span></div></div>
      <div v-if="run.status === 'interrupted'" class="alert warning">运行已中断（例如伴随服务重启）。已完成结果仍保留，可点「重试失败项」补测没完成的项目。</div>
      <section v-if="run.models.length > 1" class="panel comparison-panel"><div class="panel-heading"><div><h2>分类结果 · 模型对比</h2><p>客观题比较共同计分项；指纹和测速直接展示观测结论，不计能力分。</p></div><span class="badge neutral">分数与观测分开</span></div><div class="comparison-models"><span class="small muted">参与对比</span><label v-for="model in run.models" :key="model" class="compare-chip" :class="{ selected: compareModels.includes(model) }"><input v-model="compareModels" type="checkbox" :value="model" /><span class="mono">{{ model }}</span></label></div><div class="table-wrap"><table class="comparison-table"><thead><tr><th>测试分类</th><th v-for="model in compareModels" :key="model" class="model-column">{{ model }}</th><th>计分 / 结果数</th></tr></thead><tbody><tr v-for="row in comparison" :key="row.module"><td class="semibold">{{ moduleName(row.module) }}</td><td v-for="item in row.models" :key="item.model"><div v-if="item.score !== null" class="score-cell"><strong>{{ number(item.score, 1) }}</strong><span class="score-track"><span :style="{ width: `${item.score}%` }" /></span></div><div v-else class="comparison-conclusion"><strong>{{ item.outcome.title }}</strong><small>{{ item.outcome.detail }}</small></div></td><td class="muted mono">{{ row.kind === 'observation' ? `${row.resultCount} 项观测结果` : `${row.commonCases} / ${row.availableCases} 共同题` }}</td></tr><tr v-if="!comparison.length"><td :colspan="compareModels.length + 2" class="empty-line">结果返回后，分类评分将在这里呈现。</td></tr></tbody></table></div><div class="panel-footer"><span class="small muted">{{ isLive(run.status) ? '运行中分数为阶段结果。' : '' }}没有共同计分题时展示各自结论，不记为 0 分。N/A（{{ counts.unsupported }}）、请求错误与取消均不计分。</span></div></section>
      <section class="panel results-panel"><div class="panel-heading"><h2>逐题结果 <span class="count">{{ run.results.length }}</span></h2><span class="small muted">展开查看回答、性能与评审</span></div><div class="results-filters"><div class="search-input"><Search :size="16" /><input v-model="search" aria-label="搜索题目或模型" placeholder="搜索题目或模型…" /></div><select v-model="modelFilter" aria-label="按模型筛选结果"><option value="">全部模型</option><option v-for="model in run.models" :key="model" :value="model">{{ model }}</option></select><select v-model="moduleFilter" aria-label="按分类筛选结果"><option value="">全部分类</option><option v-for="module in modules" :key="module" :value="module">{{ moduleName(module) }}</option></select><select v-model="statusFilter" aria-label="按状态筛选结果"><option value="">全部状态</option><option v-for="(label, status) in resultLabels" :key="status" :value="status as ResultStatus">{{ label }}</option></select></div><ResultItem v-for="result in filtered" :key="result.id" :result="result" :run-id="run.id" :module-name="moduleName(result.module)" @reviewed="reviewed" /><div v-if="!filtered.length" class="empty-state compact"><LoaderCircle v-if="!run.results.length && isLive(run.status)" :size="24" class="spin" /><Search v-else :size="24" /><h3>{{ !run.results.length && isLive(run.status) ? '等待第一条结果' : '没有匹配的结果' }}</h3><p>{{ !run.results.length && isLive(run.status) ? '结果会实时显示，无需刷新页面。' : '调整筛选条件，或查看本次测试状态。' }}</p><button v-if="search || modelFilter || moduleFilter || statusFilter" class="text-button" @click="search = ''; modelFilter = ''; moduleFilter = ''; statusFilter = ''">清除筛选</button></div></section>
      <details class="panel run-config"><summary>本次运行配置与版本</summary><dl class="summary-list"><div><dt>指纹数据版本</dt><dd class="mono">{{ run.fingerprint_version }}</dd></div><div><dt>每题重复 / 并发</dt><dd>{{ run.config.repeats }} / {{ run.config.concurrency }}</dd></div><div><dt>单次输出上限 / 上下文规模</dt><dd>{{ number(run.config.max_output_tokens) }} / {{ number(run.config.context_size) }} tokens</dd></div><div><dt>裁判模型</dt><dd>{{ run.config.judge?.model || '未启用' }}</dd></div></dl></details>
      <p class="page-footnote">分数描述本次测试表现，不是 IQ 或模型身份保证。导出包含模型回答及评审，分享前请检查敏感内容。</p>
    </template>
    <ModalDialog v-if="cancelOpen" title="取消当前测试？" :busy="cancelling" @close="cancelOpen = false"><p>将停止后续调度。已经发送的请求可能仍会计费，已完成结果会保留。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div><template #footer><button class="button" :disabled="cancelling" @click="cancelOpen = false">继续测试</button><button class="button danger" :disabled="cancelling" @click="cancel"><LoaderCircle v-if="cancelling" :size="16" class="spin" />确认取消测试</button></template></ModalDialog>
    <ModalDialog v-if="retryOpen && run" title="重试失败的项目？" :busy="retrying" @close="retryOpen = false"><p>将重新请求 <strong>{{ retryable }}</strong> 个项目<template v-if="retryable > retryErrors">（其中 {{ retryErrors }} 个请求失败，{{ retryable - retryErrors }} 个上次未完成）</template>，已成功返回的项目直接保留、不再请求。</p><p class="small muted">沿用原测试的模型、题目和参数；如果已修改该密钥的地址或协议，会使用修改后的配置。新请求同样可能计费。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div><template #footer><button class="button" :disabled="retrying" @click="retryOpen = false">取消</button><button class="button primary" :disabled="retrying" @click="retry"><LoaderCircle v-if="retrying" :size="16" class="spin" /><RotateCcw v-else :size="16" />开始重试</button></template></ModalDialog>
  </section>
</template>

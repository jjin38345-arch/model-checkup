<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, ChevronDown, Clock3, FlaskConical, History, KeyRound, LoaderCircle, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { RunSummary, RunDetail, TestResult } from '../types'
import { api } from '../api'
import { categoryComparison, dateTime, errorMessage, isLive, number, runLabels } from '../utils'
const emit = defineEmits<{ open: [id: string]; start: [] }>()
const runs = ref<RunSummary[]>([])
const loading = ref(true)
const error = ref('')
const search = ref('')
const status = ref('')
const selected = ref<string[]>([])
const comparison = ref<RunDetail[]>([])
const comparing = ref(false)
const deleteTarget = ref<RunSummary | null>(null)
const deleting = ref(false)
const deleteError = ref('')
const message = ref('')
const batchOpen = ref(false)
// 自动刷新：关闭或每 5/10/15/30 秒重新读取记录；选择保存在本机浏览器
const intervals = [5, 10, 15, 30]
const autoRefresh = ref(0)
const menuOpen = ref(false)
const menu = ref<HTMLElement>()
let timer: number | undefined
try { const saved = Number(localStorage.getItem('model-checkup-history-refresh')); if (intervals.includes(saved)) autoRefresh.value = saved } catch { /* optional */ }
function setAutoRefresh(seconds: number) {
  autoRefresh.value = autoRefresh.value === seconds ? 0 : seconds; menuOpen.value = false
  try { localStorage.setItem('model-checkup-history-refresh', String(autoRefresh.value)) } catch { /* optional */ }
}
function closeMenu(event: MouseEvent) { if (menuOpen.value && menu.value && !menu.value.contains(event.target as Node)) menuOpen.value = false }
watch(autoRefresh, seconds => {
  if (timer) window.clearInterval(timer)
  timer = seconds ? window.setInterval(() => { if (!document.hidden && !deleting.value && !comparing.value && !batchOpen.value && !deleteTarget.value) void load(true) }, seconds * 1000) : undefined
}, { immediate: true })
onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => { if (timer) window.clearInterval(timer); document.removeEventListener('click', closeMenu) })
const selectable = computed(() => filtered.value.filter(run => !isLive(run.status)))
const allSelected = computed(() => selectable.value.length > 0 && selectable.value.every(run => selected.value.includes(run.id)))
const someSelected = computed(() => !allSelected.value && selectable.value.some(run => selected.value.includes(run.id)))
function toggleAll() {
  const ids = selectable.value.map(run => run.id)
  selected.value = allSelected.value ? selected.value.filter(id => !ids.includes(id)) : [...new Set([...selected.value, ...ids])]
}
const selectedRuns = computed(() => runs.value.filter(run => selected.value.includes(run.id)))
async function deleteSelected() {
  if (deleting.value || !selected.value.length) return
  deleting.value = true; deleteError.value = ''; message.value = ''
  try {
    const result = await api.deleteRuns(selected.value)
    selected.value = selected.value.filter(id => !result.deleted.includes(id))
    if (comparison.value.some(item => result.deleted.includes(item.id))) comparison.value = []
    batchOpen.value = false
    message.value = `已删除 ${result.deleted.length} 条测试记录${result.skipped.length ? `，${result.skipped.length} 条正在运行的已跳过` : ''}；密钥和指纹库未改动。`
    await load()
  } catch (e) { deleteError.value = errorMessage(e) }
  finally { deleting.value = false }
}
function closeBatch() { if (!deleting.value) { batchOpen.value = false; deleteError.value = '' } }
const keyName = (run: RunSummary) => run.profile_name || (run.profile_exists === false ? '密钥已删除' : '未记录')
function requestDelete(run: RunSummary) {
  if (isLive(run.status) || deleting.value || comparing.value) return
  deleteTarget.value = run; deleteError.value = ''
}
async function deleteRecord() {
  const run = deleteTarget.value
  if (!run || deleting.value) return
  if (isLive(run.status) || runs.value.some(item => item.id === run.id && isLive(item.status))) {
    deleteError.value = '在途任务不能删除，请等待任务结束。'
    return
  }
  deleting.value = true; deleteError.value = ''; message.value = ''
  try {
    await api.deleteRun(run.id)
    selected.value = selected.value.filter(id => id !== run.id)
    if (comparison.value.some(item => item.id === run.id)) comparison.value = []
    runs.value = runs.value.filter(item => item.id !== run.id)
    deleteTarget.value = null
    message.value = '已删除所选测试记录，密钥和指纹库未改动。'
    await load()
  } catch (e) { deleteError.value = errorMessage(e) }
  finally { deleting.value = false }
}
function closeDelete() { if (!deleting.value) { deleteTarget.value = null; deleteError.value = '' } }
const comparisonRows = computed(() => {
  const results: TestResult[] = []
  const labels: string[] = []
  comparison.value.forEach(run => run.models.forEach(model => {
    const label = `${model} · ${dateTime(run.created_at)} · ${run.id.slice(0, 6)}`
    labels.push(label)
    results.push(...run.results.filter(r => r.model === model).map(r => ({ ...r, model: label })))
  }))
  return categoryComparison(results, labels, [...new Set(results.map(r => r.module))])
})
async function compare() {
  if (comparing.value || deleting.value || selected.value.length < 2) return
  comparing.value = true; error.value = ''; comparison.value = []
  try {
    const records = await Promise.all(selected.value.map(id => api.run(id)))
    const basis = (run: RunDetail) => JSON.stringify([run.pack_version, run.scoring_version, run.protocol, run.config.max_output_tokens, run.config.context_size, run.config.repeats])
    if (records.some(run => basis(run) !== basis(records[0]!))) throw new Error('所选记录的题包、评分器、协议或运行参数不同，不能按同一口径直接比较。')
    comparison.value = records
  } catch (e) { error.value = errorMessage(e) }
  finally { comparing.value = false }
}
const filtered = computed(() => runs.value.filter(run => (!status.value || run.status === status.value) && `${run.id} ${run.models.join(' ')} ${run.profile_name ?? ''}`.toLowerCase().includes(search.value.trim().toLowerCase())).sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()))
async function load(quiet = false) {
  if (!quiet) loading.value = true
  error.value = ''
  try {
    runs.value = await api.runs()
    selected.value = selected.value.filter(id => runs.value.some(run => run.id === id && !isLive(run.status)))
    if (comparison.value.some(item => !runs.value.some(run => run.id === item.id))) comparison.value = []
  }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
onMounted(load)
</script>

<template>
  <section class="view"><header class="page-heading"><div><span class="eyebrow">RUN HISTORY</span><h1>测试记录</h1><p>回看每次检测的原始回答、模型对比与评审依据。</p></div><button class="button primary" @click="emit('start')"><FlaskConical :size="17" />新建测试</button></header>
    <div class="history-stats"><div><span class="small-icon"><History :size="18" /></span><span><strong>{{ runs.length }}</strong> 次测试</span></div><div><span class="status-dot" /><span><strong>{{ runs.filter(r => isLive(r.status)).length }}</strong> 正在运行</span></div><span class="muted small push-right">记录保存在本地伴随服务</span></div>
    <div v-if="error" class="alert error" role="alert">{{ error }}<button class="text-button" :disabled="loading || deleting" @click="load()">重试</button></div>
    <p v-if="message" class="history-message small accent-text" role="status">{{ message }}</p>
    <section v-if="comparison.length" class="panel section-body"><div class="button-row"><h2>历史同口径对比</h2><button class="text-button push-right" @click="comparison = []">收起</button></div><p class="muted">计分项只比较共同题目；指纹和测速显示结论，N/A 与请求错误不计零分。</p><div class="table-wrap"><table><thead><tr><th>分类 / 共同题数</th><th v-for="row in comparisonRows[0]?.models" :key="row.model">{{ row.model }}</th></tr></thead><tbody><tr v-for="row in comparisonRows" :key="row.module"><td>{{ row.module }} · {{ row.kind === 'observation' ? '观测结果' : `${row.commonCases} / ${row.availableCases}` }}</td><td v-for="model in row.models" :key="model.model"><span v-if="model.score !== null">{{ number(model.score, 1) }}</span><div v-else class="comparison-conclusion"><strong>{{ model.outcome.title }}</strong><small>{{ model.outcome.detail }}</small></div></td></tr></tbody></table></div></section>
    <section class="panel"><div class="history-filters"><button class="button" :disabled="selected.length < 2 || selected.length > 3 || comparing || deleting || loading" :title="selected.length > 3 ? '一次最多对比 3 条记录' : '选 2 到 3 条记录进行对比'" @click="compare">{{ comparing ? '读取中…' : `对比所选 (${Math.min(selected.length, 3)}/3)` }}</button><button class="button danger-outline" :disabled="!selected.length || comparing || deleting || loading" @click="deleteError = ''; batchOpen = true"><Trash2 :size="15" />删除所选{{ selected.length ? ` (${selected.length})` : '' }}</button><div class="search-input"><Search :size="16" /><input v-model="search" aria-label="搜索测试记录" placeholder="搜索模型、密钥名称或记录 ID…" /></div><select v-model="status" aria-label="按运行状态筛选"><option value="">全部状态</option><option v-for="(label, value) in runLabels" :key="value" :value="value">{{ label }}</option></select><div class="refresh-group"><button class="button icon-only" :disabled="loading || deleting || comparing" aria-label="刷新" title="刷新" @click="load()"><RefreshCw :size="16" :class="{ spin: loading }" /></button><div ref="menu" class="auto-refresh"><button class="button" :class="{ active: autoRefresh }" aria-haspopup="menu" :aria-expanded="menuOpen" @click="menuOpen = !menuOpen"><RefreshCw :size="15" />{{ autoRefresh ? `自动刷新 · ${autoRefresh} 秒` : '自动刷新' }}<ChevronDown :size="14" /></button><div v-if="menuOpen" class="refresh-menu" role="menu"><div class="menu-title">{{ autoRefresh ? '再点一次当前选项即关闭' : '启用自动刷新' }}</div><button v-for="seconds in intervals" :key="seconds" role="menuitemradio" :aria-checked="autoRefresh === seconds" @click="setAutoRefresh(seconds)"><span>{{ seconds }} 秒</span><Check v-if="autoRefresh === seconds" :size="15" /></button><button v-if="autoRefresh" role="menuitem" class="menu-off" @click="setAutoRefresh(autoRefresh)">关闭自动刷新</button></div></div></div></div>
      <div v-if="loading && !runs.length" class="empty-state"><LoaderCircle :size="24" class="spin" /><p>正在读取测试记录…</p></div>
      <div v-else-if="!runs.length" class="empty-state"><span class="empty-icon"><Clock3 :size="28" /></span><h3>第一份检测报告，从这里开始</h3><p>选择多个模型进行测试，结果将自动保存在此处。</p><button class="button primary" @click="emit('start')">开始测试<ArrowRight :size="16" /></button></div>
      <div v-else class="table-wrap"><table class="history-table"><thead><tr><th><input type="checkbox" :checked="allSelected" :indeterminate="someSelected" :disabled="!selectable.length || deleting || comparing" aria-label="全选当前列表" title="全选 / 取消全选（正在运行的除外）" @change="toggleAll" /></th><th>创建时间 / 记录</th><th>测试密钥</th><th>参与模型</th><th>状态</th><th>完成情况</th><th class="align-right">操作</th></tr></thead><tbody><tr v-for="run in filtered" :key="run.id"><td><input v-model="selected" type="checkbox" :value="run.id" :aria-label="`选择记录 ${run.id}`" :disabled="deleting || comparing || isLive(run.status)" /></td><td><strong>{{ dateTime(run.created_at) }}</strong><span class="cell-sub mono">{{ run.id.slice(0, 12) }}</span></td><td><span class="key-name" :class="{ missing: !run.profile_name }"><KeyRound :size="13" />{{ keyName(run) }}</span><span v-if="run.protocol" class="cell-sub">{{ run.protocol }}</span></td><td><div class="history-models"><span v-for="model in run.models.slice(0, 3)" :key="model" class="model-name mono">{{ model }}</span><span v-if="run.models.length > 3" class="small muted">另 {{ run.models.length - 3 }} 个模型</span></div></td><td><span class="badge" :class="run.status"><span v-if="isLive(run.status)" class="status-dot" />{{ runLabels[run.status] }}</span></td><td class="mono">{{ run.completed }} <span class="muted">/ {{ run.total }}</span></td><td class="align-right"><div class="history-actions"><button class="text-button" :aria-label="`查看 ${run.id} 检测结果`" @click="emit('open', run.id)">查看结果<ArrowRight :size="15" /></button><button class="text-button danger-text" :disabled="isLive(run.status) || deleting || comparing || loading" :title="isLive(run.status) ? '在途任务不能删除' : '仅删除此条测试记录'" :aria-label="`删除测试记录 ${run.id}`" @click="requestDelete(run)"><Trash2 :size="14" />删除</button></div><span v-if="isLive(run.status)" class="cell-sub">在途任务不可删除</span></td></tr><tr v-if="!filtered.length"><td colspan="7" class="empty-line">没有匹配记录，请调整搜索或筛选条件。</td></tr></tbody></table></div>
      <div v-if="runs.length" class="panel-footer"><span class="small muted">共 {{ filtered.length }} 条记录 · 点击查看结果，可导出 JSON 或 CSV。</span></div>
    </section>
    <ModalDialog v-if="batchOpen" :title="`删除所选的 ${selected.length} 条测试记录？`" :busy="deleting" @close="closeBatch">
      <p>将删除这些记录及其结果，无法撤销。不会删除 API 密钥、指纹库或其他测试记录；正在运行的记录会自动跳过。</p>
      <ul class="batch-list"><li v-for="run in selectedRuns.slice(0, 8)" :key="run.id"><span>{{ dateTime(run.created_at) }}</span><span>{{ keyName(run) }}</span><span class="mono">{{ run.models.join('、') }}</span></li><li v-if="selectedRuns.length > 8" class="muted">另 {{ selectedRuns.length - 8 }} 条…</li></ul>
      <div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div>
      <template #footer><button class="button" :disabled="deleting" @click="closeBatch">取消</button><button class="button danger" :disabled="deleting" @click="deleteSelected"><LoaderCircle v-if="deleting" :size="16" class="spin" />确认删除 {{ selected.length }} 条</button></template>
    </ModalDialog>
    <ModalDialog v-if="deleteTarget" title="删除这条测试记录？" :busy="deleting" @close="closeDelete">
      <p>将删除本条记录及其结果，无法撤销。不会删除 API 密钥、指纹库或其他测试记录。</p>
      <dl class="confirmation-list"><div><dt>创建时间</dt><dd>{{ dateTime(deleteTarget.created_at) }}</dd></div><div><dt>测试密钥</dt><dd>{{ keyName(deleteTarget) }}</dd></div><div><dt>模型</dt><dd>{{ deleteTarget.models.join('、') }}</dd></div><div><dt>记录</dt><dd class="mono">{{ deleteTarget.id }}</dd></div></dl>
      <div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div>
      <template #footer><button class="button" :disabled="deleting" @click="closeDelete">取消</button><button class="button danger" :disabled="deleting || isLive(deleteTarget.status)" @click="deleteRecord"><LoaderCircle v-if="deleting" :size="16" class="spin" />确认删除</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.history-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 10px 16px; }
.history-message { margin-bottom: 14px; }
.history-table th:first-child { min-width: 64px; }
.history-filters > .button { margin-left: 0; }
.history-filters .search-input { flex: 1 1 260px; }
.refresh-group { display: flex; gap: 8px; margin-left: auto; }
.icon-only { padding-left: 11px; padding-right: 11px; }
.auto-refresh { position: relative; }
.auto-refresh > .button.active { border-color: var(--primary); color: var(--primary-text); background: var(--primary-soft); }
.refresh-menu { position: absolute; right: 0; top: calc(100% + 6px); z-index: 20; min-width: 190px; padding: 6px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface); box-shadow: 0 10px 30px rgb(0 0 0 / .12); }
.refresh-menu .menu-title { padding: 8px 10px; border-bottom: 1px solid var(--border); margin-bottom: 4px; font-size: calc(12px * var(--font-scale, 1)); font-weight: 600; }
.refresh-menu button { display: flex; width: 100%; align-items: center; justify-content: space-between; padding: 8px 10px; border: 0; border-radius: 6px; background: transparent; color: var(--text); font: inherit; font-size: calc(13px * var(--font-scale, 1)); cursor: pointer; text-align: left; }
.refresh-menu button:hover { background: var(--surface-subtle); }
.refresh-menu button svg { color: var(--primary); }
.refresh-menu .menu-off { color: var(--muted); border-top: 1px solid var(--border); border-radius: 0 0 6px 6px; margin-top: 4px; }
.key-name { display: inline-flex; align-items: center; gap: 5px; font-weight: 550; overflow-wrap: anywhere; }
.key-name svg { color: var(--muted); flex: 0 0 auto; }
.key-name.missing { color: var(--muted); font-weight: 400; }
.batch-list { display: grid; gap: 6px; margin: 12px 0; padding: 0; list-style: none; font-size: calc(12px * var(--font-scale, 1)); }
.batch-list li { display: grid; grid-template-columns: max-content max-content minmax(0, 1fr); gap: 12px; padding: 6px 10px; border-radius: 6px; background: var(--surface-subtle); overflow-wrap: anywhere; }
</style>

<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, ChevronDown, Clock3, FlaskConical, History, KeyRound, LoaderCircle, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { RunSummary, RunDetail, TestResult } from '../types'
import { api } from '../api'
import { categoryComparison, dateTime, errorMessage, isLive, number, runLabels } from '../utils'
const emit = defineEmits<{ open: [id: string]; start: [] }>()
const pageSize = 25
const runs = ref<RunSummary[]>([])
const total = ref(0)
const overallTotal = ref(0)
const liveTotal = ref(0)
const offset = ref(0)
const loading = ref(true)
const selectingAll = ref(false)
const error = ref('')
const search = ref('')
const status = ref('')
const selected = ref<string[]>([])
const selectionDetails = ref<Record<string, RunSummary>>({})
const comparison = ref<RunDetail[]>([])
const comparing = ref(false)
const deleteTarget = ref<RunSummary | null>(null)
const deleting = ref(false)
const deleteError = ref('')
const message = ref('')
const batchOpen = ref(false)
// 自动刷新只读取当前页；频率偏好保存在本机浏览器。
const intervals = [5, 10, 15, 30]
const autoRefresh = ref(0)
const menuOpen = ref(false)
const activeMenuIndex = ref(0)
const menu = ref<HTMLElement>()
const menuPanel = ref<HTMLElement>()
const menuButton = ref<HTMLButtonElement>()
let timer: number | undefined
let filterTimer: number | undefined
let loadGeneration = 0
try { const saved = Number(localStorage.getItem('model-checkup-history-refresh')); if (intervals.includes(saved)) autoRefresh.value = saved } catch { /* optional */ }
function menuItems() { return Array.from(menuPanel.value?.querySelectorAll<HTMLButtonElement>('[role="menuitemradio"], [role="menuitem"]') || []) }
async function focusMenuItem(index: number) {
  await nextTick()
  const items = menuItems()
  if (!items.length) return
  activeMenuIndex.value = (index + items.length) % items.length
  items[activeMenuIndex.value]?.focus()
}
function openAutoMenu(index?: number) {
  menuOpen.value = true
  const selected = intervals.indexOf(autoRefresh.value)
  void focusMenuItem(index ?? (selected >= 0 ? selected : 0))
}
function closeAutoMenu(restoreFocus = false) {
  menuOpen.value = false
  if (restoreFocus) void nextTick(() => menuButton.value?.focus())
}
function toggleAutoMenu() { if (menuOpen.value) closeAutoMenu(true); else openAutoMenu() }
function onMenuTriggerKeydown(event: KeyboardEvent) {
  if (event.key === 'ArrowDown') { event.preventDefault(); openAutoMenu(0) }
  else if (event.key === 'ArrowUp') { event.preventDefault(); openAutoMenu(autoRefresh.value ? intervals.length : intervals.length - 1) }
}
function onMenuKeydown(event: KeyboardEvent) {
  const items = menuItems()
  if (!items.length) return
  if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); closeAutoMenu(true); return }
  if (event.key === 'Tab') { closeAutoMenu(); return }
  let next: number | null = null
  if (event.key === 'ArrowDown') next = activeMenuIndex.value + 1
  else if (event.key === 'ArrowUp') next = activeMenuIndex.value - 1
  else if (event.key === 'Home') next = 0
  else if (event.key === 'End') next = items.length - 1
  if (next !== null) { event.preventDefault(); void focusMenuItem(next) }
}
function setAutoRefresh(seconds: number) {
  autoRefresh.value = autoRefresh.value === seconds ? 0 : seconds
  closeAutoMenu(true)
  try { localStorage.setItem('model-checkup-history-refresh', String(autoRefresh.value)) } catch { /* optional */ }
}
function closeMenu(event: MouseEvent) { if (menuOpen.value && menu.value && !menu.value.contains(event.target as Node)) closeAutoMenu() }
watch(autoRefresh, seconds => {
  if (timer) window.clearInterval(timer)
  timer = seconds ? window.setInterval(() => { if (!document.hidden && !deleting.value && !comparing.value && !batchOpen.value && !deleteTarget.value && !selectingAll.value) void load(true) }, seconds * 1000) : undefined
}, { immediate: true })
watch([search, status], () => {
  loadGeneration++
  if (filterTimer) window.clearTimeout(filterTimer)
  filterTimer = window.setTimeout(() => { offset.value = 0; void load() }, 250)
})
watch(selected, ids => {
  const allowed = new Set(ids)
  for (const id of Object.keys(selectionDetails.value)) if (!allowed.has(id)) delete selectionDetails.value[id]
})
const selectable = computed(() => runs.value.filter(run => !isLive(run.status)))
const allSelected = computed(() => selectable.value.length > 0 && selectable.value.every(run => selected.value.includes(run.id)))
const someSelected = computed(() => !allSelected.value && selectable.value.some(run => selected.value.includes(run.id)))
const selectedRuns = computed(() => selected.value.map(id => selectionDetails.value[id]).filter((run): run is RunSummary => !!run))
const selectedOutsidePage = computed(() => selected.value.filter(id => !runs.value.some(run => run.id === id)).length)
const pageStart = computed(() => total.value ? offset.value + 1 : 0)
const pageEnd = computed(() => Math.min(offset.value + runs.value.length, total.value))
const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
const hasFilters = computed(() => !!search.value.trim() || !!status.value)
function toggleRun(run: RunSummary) {
  if (isLive(run.status)) return
  if (selected.value.includes(run.id)) selected.value = selected.value.filter(id => id !== run.id)
  else { selected.value = [...selected.value, run.id]; selectionDetails.value[run.id] = run }
}
function toggleAll() {
  const ids = selectable.value.map(run => run.id)
  selected.value = allSelected.value ? selected.value.filter(id => !ids.includes(id)) : [...new Set([...selected.value, ...ids])]
  for (const run of selectable.value) if (selected.value.includes(run.id)) selectionDetails.value[run.id] = run
}
async function selectAllFiltered() {
  if (selectingAll.value || deleting.value || comparing.value || !total.value) return
  selectingAll.value = true; error.value = ''; message.value = ''
  try {
    const result = await api.runIds({ status: status.value, query: search.value, excludeLive: true })
    selected.value = result.ids
    for (const run of runs.value) if (selected.value.includes(run.id)) selectionDetails.value[run.id] = run
    message.value = `已选择当前筛选中可删除的 ${result.total} 条记录（在途任务未选）${result.ids.some(id => !selectionDetails.value[id]) ? '，包含其他页记录' : ''}。`
  } catch (e) { error.value = errorMessage(e) }
  finally { selectingAll.value = false }
}
function changePage(nextOffset: number) {
  if (loading.value || deleting.value || comparing.value) return
  offset.value = Math.max(0, nextOffset)
  void load()
}
async function deleteSelected() {
  if (deleting.value || !selected.value.length) return
  deleting.value = true; deleteError.value = ''; message.value = ''
  // 后端单次最多接收 500 个 ID；全选筛选结果可能远多于此，按批提交并汇总。
  const deleted: string[] = []
  const skipped: string[] = []
  const processed = new Set<string>()
  try {
    for (let start = 0; start < selected.value.length; start += 500) {
      const chunk = selected.value.slice(start, start + 500)
      const result = await api.deleteRuns(chunk)
      // 这一批已成功（包括服务端跳过的）；中途失败后它们不应留在选择里再次提交。
      chunk.forEach(id => processed.add(id))
      deleted.push(...result.deleted); skipped.push(...result.skipped)
    }
    const skippedSet = new Set(skipped)
    selected.value = selected.value.filter(id => skippedSet.has(id))
    if (comparison.value.some(item => deleted.includes(item.id))) comparison.value = []
    batchOpen.value = false
    message.value = `已删除 ${deleted.length} 条测试记录${skipped.length ? `，${skipped.length} 条正在运行的已跳过` : ''}；密钥和指纹库未改动。`
    await load()
  } catch (e) {
    // 中途失败：去掉已处理批次（成功删除或服务端已判定跳过），保留尚未提交的项供重试。
    if (processed.size) selected.value = selected.value.filter(id => !processed.has(id))
    deleteError.value = (deleted.length ? `已删除 ${deleted.length} 条，但后续批次失败：` : '') + errorMessage(e)
    await load()
  } finally { deleting.value = false }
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
    if (records.some(run => isLive(run.status))) throw new Error('在途任务尚不能比较，请等待完成后再试。')
    const basis = (run: RunDetail) => JSON.stringify([run.pack_version, run.scoring_version, run.protocol, run.config.max_output_tokens, run.config.context_size, run.config.repeats])
    if (records.some(run => basis(run) !== basis(records[0]!))) throw new Error('所选记录的题包、评分器、协议或运行参数不同，不能按同一口径直接比较。')
    comparison.value = records
  } catch (e) { error.value = errorMessage(e) }
  finally { comparing.value = false }
}
async function load(quiet = false) {
  const own = ++loadGeneration
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const page = await api.runs({ limit: pageSize, offset: offset.value, status: status.value, query: search.value })
    if (own !== loadGeneration) return
    if (!page.items.length && page.total > 0 && offset.value >= page.total) {
      offset.value = Math.floor((page.total - 1) / pageSize) * pageSize
      await load(quiet)
      return
    }
    runs.value = page.items
    total.value = page.total; overallTotal.value = page.overall_total; liveTotal.value = page.live_total
    for (const run of runs.value) if (selected.value.includes(run.id)) selectionDetails.value[run.id] = run
  }
  catch (e) { if (own === loadGeneration) error.value = errorMessage(e) }
  finally { if (own === loadGeneration) loading.value = false }
}
onMounted(() => { document.addEventListener('click', closeMenu); void load() })
onBeforeUnmount(() => {
  loadGeneration++
  if (timer) window.clearInterval(timer)
  if (filterTimer) window.clearTimeout(filterTimer)
  document.removeEventListener('click', closeMenu)
})
</script>

<template>
  <section class="view"><header class="page-heading"><div><span class="eyebrow">RUN HISTORY</span><h1>测试记录</h1><p>回看每次检测的原始回答、模型对比与评审依据。</p></div><button class="button primary" @click="emit('start')"><FlaskConical :size="17" />新建测试</button></header>
    <div class="history-stats"><div><span class="small-icon"><History :size="18" /></span><span><strong>{{ overallTotal }}</strong> 次测试</span></div><div><span class="status-dot" /><span><strong>{{ liveTotal }}</strong> 正在运行</span></div><span class="muted small push-right">记录保存在本地伴随服务</span></div>
    <div v-if="error" class="alert error" role="alert">{{ error }}<button class="text-button" :disabled="loading || deleting" @click="load()">重试</button></div>
    <p v-if="message" class="history-message small accent-text" role="status">{{ message }}</p>
    <section v-if="comparison.length" class="panel section-body"><div class="button-row"><h2>历史同口径对比</h2><button class="text-button push-right" @click="comparison = []">收起</button></div><p class="muted">计分项只比较共同题目；指纹和测速显示结论，N/A 与请求错误不计零分。</p><div class="table-wrap"><table><thead><tr><th>分类 / 共同题数</th><th v-for="row in comparisonRows[0]?.models" :key="row.model">{{ row.model }}</th></tr></thead><tbody><tr v-for="row in comparisonRows" :key="row.module"><td>{{ row.module }} · {{ row.kind === 'observation' ? '观测结果' : `${row.commonCases} / ${row.availableCases}` }}</td><td v-for="model in row.models" :key="model.model"><span v-if="model.score !== null">{{ number(model.score, 1) }}</span><div v-else class="comparison-conclusion"><strong>{{ model.outcome.title }}</strong><small>{{ model.outcome.detail }}</small></div></td></tr></tbody></table></div></section>
    <section class="panel"><div class="history-filters"><button class="button" :disabled="selected.length < 2 || selected.length > 3 || comparing || deleting || loading" :title="selected.length > 3 ? '一次最多对比 3 条记录' : '选 2 到 3 条记录进行对比'" @click="compare">{{ comparing ? '读取中…' : `对比所选 (${Math.min(selected.length, 3)}/3)` }}</button><button class="button" :disabled="!total || selectingAll || comparing || deleting || loading" @click="selectAllFiltered"><Check :size="15" />{{ selectingAll ? '正在选择…' : `全选筛选结果 (${total})` }}</button><button class="button danger-outline" :disabled="!selected.length || comparing || deleting || loading" @click="deleteError = ''; batchOpen = true"><Trash2 :size="15" />删除所选{{ selected.length ? ` (${selected.length})` : '' }}</button><div class="search-input"><Search :size="16" /><input v-model="search" aria-label="搜索测试记录" placeholder="搜索模型、密钥名称或记录 ID…" /></div><select v-model="status" aria-label="按运行状态筛选"><option value="">全部状态</option><option v-for="(label, value) in runLabels" :key="value" :value="value">{{ label }}</option></select><div class="refresh-group"><button class="button icon-only" :disabled="loading || deleting || comparing" aria-label="刷新" title="刷新" @click="load()"><RefreshCw :size="16" :class="{ spin: loading }" /></button><div ref="menu" class="auto-refresh"><button id="history-refresh-trigger" ref="menuButton" class="button" :class="{ active: autoRefresh }" aria-haspopup="menu" aria-controls="history-refresh-menu" :aria-expanded="menuOpen" @click="toggleAutoMenu" @keydown="onMenuTriggerKeydown"><RefreshCw :size="15" />{{ autoRefresh ? `自动刷新 · ${autoRefresh} 秒` : '自动刷新' }}<ChevronDown :size="14" /></button><div v-if="menuOpen" id="history-refresh-menu" ref="menuPanel" class="refresh-menu" role="menu" aria-labelledby="history-refresh-trigger" @keydown="onMenuKeydown"><div class="menu-title">{{ autoRefresh ? '再点一次当前选项即关闭' : '启用自动刷新' }}</div><button v-for="(seconds, index) in intervals" :key="seconds" role="menuitemradio" :aria-checked="autoRefresh === seconds" :tabindex="activeMenuIndex === index ? 0 : -1" @click="setAutoRefresh(seconds)"><span>{{ seconds }} 秒</span><Check v-if="autoRefresh === seconds" :size="15" /></button><button v-if="autoRefresh" role="menuitem" class="menu-off" :tabindex="activeMenuIndex === intervals.length ? 0 : -1" @click="setAutoRefresh(autoRefresh)">关闭自动刷新</button></div></div></div></div>
      <div v-if="loading && !runs.length" class="empty-state"><LoaderCircle :size="24" class="spin" /><p>正在读取测试记录…</p></div>
      <div v-else-if="!overallTotal && !hasFilters && !error" class="empty-state"><span class="empty-icon"><Clock3 :size="28" /></span><h3>第一份检测报告，从这里开始</h3><p>选择多个模型进行测试，结果将自动保存在此处。</p><button class="button primary" @click="emit('start')">开始测试<ArrowRight :size="16" /></button></div>
      <div v-else class="table-wrap"><table class="history-table"><thead><tr><th><input type="checkbox" :checked="allSelected" :indeterminate="someSelected" :disabled="!selectable.length || deleting || comparing" aria-label="全选本页" title="全选 / 取消全选本页（正在运行的除外）" @change="toggleAll" /></th><th>创建时间 / 记录</th><th>测试密钥</th><th>参与模型</th><th>状态</th><th>完成情况</th><th class="align-right">操作</th></tr></thead><tbody><tr v-for="run in runs" :key="run.id"><td><input :checked="selected.includes(run.id)" type="checkbox" :value="run.id" :aria-label="`选择记录 ${run.id}`" :disabled="deleting || comparing || isLive(run.status)" @change="toggleRun(run)" /></td><td><strong>{{ dateTime(run.created_at) }}</strong><span class="cell-sub mono">{{ run.id.slice(0, 12) }}</span></td><td><span class="key-name" :class="{ missing: !run.profile_name }"><KeyRound :size="13" />{{ keyName(run) }}</span><span v-if="run.protocol" class="cell-sub">{{ run.protocol }}</span></td><td><div class="history-models"><span v-for="model in run.models.slice(0, 3)" :key="model" class="model-name mono">{{ model }}</span><span v-if="run.models.length > 3" class="small muted">另 {{ run.models.length - 3 }} 个模型</span></div></td><td><span class="badge" :class="run.status"><span v-if="isLive(run.status)" class="status-dot" />{{ runLabels[run.status] }}</span></td><td class="mono">{{ run.completed }} <span class="muted">/ {{ run.total }}</span></td><td class="align-right"><div class="history-actions"><button class="text-button" :aria-label="`查看 ${run.id} 检测结果`" @click="emit('open', run.id)">查看结果<ArrowRight :size="15" /></button><button class="text-button danger-text" :disabled="isLive(run.status) || deleting || comparing || loading" :title="isLive(run.status) ? '在途任务不能删除' : '仅删除此条测试记录'" :aria-label="`删除测试记录 ${run.id}`" @click="requestDelete(run)"><Trash2 :size="14" />删除</button></div><span v-if="isLive(run.status)" class="cell-sub">在途任务不可删除</span></td></tr><tr v-if="!runs.length && !loading"><td colspan="7" class="empty-line">没有匹配记录，请调整搜索或筛选条件。</td></tr></tbody></table></div>
      <div v-if="selected.length" class="selection-summary small" role="status"><span>已选 <strong>{{ selected.length }}</strong> 条记录<span v-if="selectedOutsidePage">，其中 {{ selectedOutsidePage }} 条在其他页或其他筛选范围</span>。</span><button class="text-button" :disabled="deleting || comparing" @click="selected = []">清空选择</button></div>
      <div v-if="overallTotal" class="panel-footer history-footer"><span class="small muted">筛选共 {{ total }} 条 · 当前 {{ pageStart }}–{{ pageEnd }} 条 · 点击查看结果，可导出 JSON 或 CSV。历史会持续占用本地磁盘，可在本页手动删除。</span><div class="pagination" aria-label="历史分页"><button class="button small-button" :disabled="loading || offset === 0" @click="changePage(offset - pageSize)">上一页</button><span class="small muted">第 {{ Math.floor(offset / pageSize) + 1 }} / {{ pageCount }} 页</span><button class="button small-button" :disabled="loading || offset + pageSize >= total" @click="changePage(offset + pageSize)">下一页</button></div></div>
    </section>
    <ModalDialog v-if="batchOpen" :title="`删除所选的 ${selected.length} 条测试记录？`" :busy="deleting" @close="closeBatch">
      <p>将删除这些记录及其结果，无法撤销。不会删除 API 密钥、指纹库或其他测试记录；正在运行的记录会自动跳过。</p><p v-if="selectedOutsidePage" class="muted">本次选择包含 {{ selectedOutsidePage }} 条不在当前页的记录，删除范围以已选数量为准。</p>
      <ul class="batch-list"><li v-for="run in selectedRuns.slice(0, 8)" :key="run.id"><span>{{ dateTime(run.created_at) }}</span><span>{{ keyName(run) }}</span><span class="mono">{{ run.models.join('、') }}</span></li><li v-if="selectedRuns.length > 8" class="muted">另 {{ selectedRuns.length - 8 }} 条已查看摘要…</li><li v-if="selected.length > selectedRuns.length" class="muted">另 {{ selected.length - selectedRuns.length }} 条其他页记录未展开摘要，仍包含在本次选择中。</li></ul>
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
.selection-summary { display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 10px 16px; border-top: 1px solid var(--border); background: var(--surface-subtle); }
.history-footer { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.pagination { display: flex; align-items: center; gap: 8px; flex: none; }
.batch-list { display: grid; gap: 6px; margin: 12px 0; padding: 0; list-style: none; font-size: calc(12px * var(--font-scale, 1)); }
.batch-list li { display: grid; grid-template-columns: max-content max-content minmax(0, 1fr); gap: 12px; padding: 6px 10px; border-radius: 6px; background: var(--surface-subtle); overflow-wrap: anywhere; }
@media (max-width: 640px) { .selection-summary { align-items: flex-start; } .pagination { width: 100%; justify-content: space-between; } .refresh-group { margin-left: 0; } }
</style>

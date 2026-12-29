<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { ArrowRight, Check, ChevronDown, Clock3, FlaskConical, History, KeyRound, LoaderCircle, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { Catalog, RunSummary } from '../types'
import { dateTime, isLive, resultLabels, runLabels } from '../utils'
import { resultCountSummary } from '../schedule'
import { compareCases, useHistory } from '../useHistory'
const props = defineProps<{ catalog?: Catalog | null }>()
const emit = defineEmits<{ open: [id: string]; start: [] }>()
const { pageSize, runs, total, overallTotal, liveTotal, offset, search, status, caseId, outcome, hasFilters, resetFilters, remember,
  loading, busy, selectingAll, error, message, selected, selectedSet, selectedRuns, selectedOutsidePage, selectable, allSelected, someSelected,
  comparison, comparing, compare, toggleRun, toggleAll, clearSelection, selectAllFiltered, pageStart, pageEnd, pageCount, changePage, load,
  batch, batchOpen, batchReport, requestBatch, closeBatch, deleteSelected, deleting, deleteError, deleteTarget, requestDelete, closeDelete, deleteRecord,
} = useHistory()
const keyName = (run: RunSummary) => run.profile_name || (run.profile_exists === false ? '连接已删除' : '未记录')
const comparisonData = computed(() => compareCases(comparison.value))
const breakdown = computed(() => {
  const report = batchReport.value
  return report ? [
    { label: '已删除', ids: report.deleted }, { label: '在途已跳过', ids: report.skipped },
    { label: '已不存在', ids: report.missing }, { label: '已提交，结果待核实', ids: report.uncertain },
    { label: '未提交', ids: report.pending },
  ] : []
})
function openRun(id: string, event: Event) {
  remember(id, event.currentTarget as HTMLElement | null)
  emit('open', id)
}
const comparisonTitle = ref<HTMLElement>()
watch(comparison, async rows => {
  if (rows.length) { await nextTick(); comparisonTitle.value?.focus() }
})

// 自动刷新只读取当前页；频率偏好保存在本机浏览器。
const intervals = [5, 10, 15, 30]
const autoRefresh = ref(0)
const menuOpen = ref(false)
const activeMenuIndex = ref(0)
const menu = ref<HTMLElement>()
const menuPanel = ref<HTMLElement>()
const menuButton = ref<HTMLButtonElement>()
let timer: number | undefined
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
  timer = seconds ? window.setInterval(() => { if (!document.hidden && !busy.value) void load(true) }, seconds * 1000) : undefined
}, { immediate: true })
onMounted(() => document.addEventListener('click', closeMenu))
onBeforeUnmount(() => { clearInterval(timer); document.removeEventListener('click', closeMenu) })
</script>

<template>
  <section class="view history-view">
    <header class="page-heading">
      <div><span class="eyebrow">RUN HISTORY</span><h1>测试记录</h1><p>按题目和结果找回报告，选择 2–3 份逐题核对测试条件。</p></div>
      <button class="button primary" @click="emit('start')"><FlaskConical :size="17" />新建测试</button>
    </header>
    <div class="history-stats">
      <div><span class="small-icon"><History :size="18" /></span><span>全部 <strong>{{ overallTotal }}</strong></span></div>
      <div><span v-if="liveTotal" class="status-dot" /><span>在途 <strong>{{ liveTotal }}</strong></span></div>
      <div v-if="hasFilters"><span>符合筛选 <strong>{{ loading ? '…' : total }}</strong></span></div>
      <div class="refresh-group push-right">
        <button class="button icon-only" :disabled="busy" aria-label="刷新" title="刷新" @click="load()"><RefreshCw :size="16" :class="{ spin: loading }" /></button>
        <div ref="menu" class="auto-refresh">
          <button id="history-refresh-trigger" ref="menuButton" class="button" :class="{ active: autoRefresh }" aria-haspopup="menu" aria-controls="history-refresh-menu" :aria-expanded="menuOpen" @click="toggleAutoMenu" @keydown="onMenuTriggerKeydown">
            {{ autoRefresh ? `自动刷新 · ${autoRefresh} 秒` : '自动刷新' }}<ChevronDown :size="14" />
          </button>
          <div v-if="menuOpen" id="history-refresh-menu" ref="menuPanel" class="refresh-menu" role="menu" aria-labelledby="history-refresh-trigger" @keydown="onMenuKeydown">
            <div class="menu-title">{{ autoRefresh ? '再点当前选项即可关闭' : '启用自动刷新' }}</div>
            <button v-for="(seconds, index) in intervals" :key="seconds" role="menuitemradio" :aria-checked="autoRefresh === seconds" :tabindex="activeMenuIndex === index ? 0 : -1" @click="setAutoRefresh(seconds)">每 {{ seconds }} 秒<Check v-if="autoRefresh === seconds" :size="14" /></button>
            <button v-if="autoRefresh" class="menu-off" role="menuitem" :tabindex="activeMenuIndex === intervals.length ? 0 : -1" @click="setAutoRefresh(0)">关闭自动刷新</button>
          </div>
        </div>
      </div>
    </div>
    <section class="panel" aria-label="报告索引">
      <div class="history-filters">
        <div class="search-input"><Search :size="16" /><input v-model="search" type="search" aria-label="搜索测试记录" maxlength="200" placeholder="模型、连接名称或记录 ID" /></div>
        <select v-model="caseId" aria-label="按题目筛选">
          <option value="">全部题目</option>
          <option v-if="caseId && !props.catalog?.cases.some(c => c.id === caseId)" :value="caseId">{{ caseId }}（历史题目）</option>
          <option v-for="item in props.catalog?.cases || []" :key="item.id" :value="item.id">{{ item.title }}</option>
        </select>
        <select v-model="outcome" aria-label="按结果类型筛选"><option value="">全部结果</option><option v-for="(label, value) in resultLabels" :key="value" :value="value">{{ label }}</option><option value="reviewed">已评分</option></select>
        <select v-model="status" aria-label="按运行状态筛选"><option value="">全部状态</option><option v-for="(label, value) in runLabels" :key="value" :value="value">{{ label }}</option></select>
        <button class="text-button" :disabled="!hasFilters" @click="resetFilters">重置</button>
      </div>
      <div v-if="error" class="alert error" role="alert">{{ error }}<button class="text-button" :disabled="busy" @click="load()">刷新列表</button></div>
      <div id="history-list" class="selection-summary small" tabindex="-1" aria-label="选择和批量操作">
        <label class="select-page"><input type="checkbox" :checked="allSelected" :indeterminate="someSelected" :disabled="!selectable.length || busy" aria-label="全选本页" @change="toggleAll" />本页</label>
        <button class="text-button" :disabled="!total || busy" @click="selectAllFiltered">{{ selectingAll ? '正在选择…' : '全选筛选结果' }}</button>
        <button v-if="selected.length || selectingAll" class="text-button" :disabled="deleting" @click="clearSelection">清空选择</button>
        <div class="selection-actions push-right">
          <button class="button small-button" :disabled="selected.length < 2 || selected.length > 3 || busy"
            :title="selected.length >= 2 && selected.length <= 3 && selectedRuns.length === selected.length ? selectedRuns.map(run => run.models.join('、')).join(' / ') : '选 2–3 份报告对比'"
            @click="compare">{{ comparing ? '读取中…' : '对比所选' }}</button>
          <button class="button small-button danger-outline" :disabled="!selected.length || busy" @click="requestBatch"><Trash2 :size="15" />删除所选{{ selected.length ? ` (${selected.length})` : '' }}</button>
        </div>
      </div>
      <p v-if="selected.length" class="history-message small" role="status">已选 <strong>{{ selected.length }}</strong> 条，其他页 {{ selectedOutsidePage }} 条。更改筛选会清空选择；在途记录不可选。</p>
      <p v-if="message" class="history-message small accent-text" role="status">{{ message }}</p>
      <section v-if="comparison.length" class="compare-body">
        <div class="button-row"><h2 ref="comparisonTitle" tabindex="-1">逐题对比</h2><button class="text-button push-right" @click="comparison = []">收起对比</button></div>
        <p class="small muted">按题目与轮次并排展示，不混合排名。上限按实际请求展示，旧鹈鹕缺少预算时按 8,192 还原；其他未知项不推断为相同。</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="逐题对比，可横向滚动">
          <table class="compare-table" :style="{ '--matrix-width': `${(comparisonData.columns.length + 1) * 186}px` }">
            <thead><tr><th scope="col">题目 / 条件</th><th v-for="({run, model}, i) in comparisonData.columns" :key="i" scope="col">
              <strong>{{ model }}</strong><span class="cell-sub">{{ dateTime(run.created_at) }} · {{ run.id.slice(0, 8) }}</span>
            </th></tr></thead>
            <tbody v-for="row in comparisonData.rows" :key="`${row.id}-${row.repeat}`">
              <tr><th scope="row">{{ row.title }} · 第 {{ row.repeat }} 轮</th><td v-for="(cell,i) in row.cells" :key="i"><strong>{{ cell.title }}</strong></td></tr>
              <tr><td :colspan="row.cells.length + 1">
                <details :open="row.differences.length > 0">
                  <summary><span v-if="row.differences.length" class="difference">不同：{{ row.differences.join('、') }}。</span><span v-if="row.missing.length">无法核实：{{ row.missing.join('、') }}。</span><span v-if="!row.differences.length && !row.missing.length">记录条件一致。</span> 核对依据</summary>
                  <table class="basis-table"><tbody><tr v-for="field in row.fields" :key="field" :class="{ difference: row.differences.includes(field) }"><th scope="row">{{ field }}</th>
                    <td v-for="(cell, i) in row.cells" :key="i" :title="cell.values?.[field]">{{ field === '题目快照' ? cell.values?.[field]?.slice(0, 12) || '未记录' : cell.values?.[field] || '未记录' }}</td>
                  </tr></tbody></table>
                </details>
              </td></tr>
            </tbody>
          </table>
        </div>
      </section>
      <div v-if="loading && !runs.length" class="empty-state" role="status"><LoaderCircle :size="24" class="spin" /><p>正在读取测试记录…</p></div>
      <div v-else-if="!overallTotal && !hasFilters && !error" class="empty-state"><span class="empty-icon"><Clock3 :size="28" /></span><h3>第一份检测报告，从这里开始</h3><p>完成测试后，报告会自动保存在本地。</p><button class="button primary" @click="emit('start')">开始测试<ArrowRight :size="16" /></button></div>
      <div v-else-if="!runs.length && !error" class="empty-state"><Search :size="24" /><p>没有符合条件的记录</p><button class="text-button" @click="resetFilters">清除筛选</button></div>
      <div v-else-if="runs.length" class="run-index" :aria-busy="loading">
        <article v-for="run in runs" :key="run.id" class="run-line" :class="{ chosen: selectedSet.has(run.id) }">
          <label class="run-check"><input :checked="selectedSet.has(run.id)" type="checkbox" :value="run.id" :aria-label="`选择记录 ${run.id}`" :disabled="busy || isLive(run.status)" @change="toggleRun(run)" /></label>
          <div class="run-time"><strong>{{ dateTime(run.created_at) }}</strong><span class="cell-sub mono" :title="run.id">{{ run.id.slice(0, 12) }}</span></div>
          <div class="run-models">
            <div class="history-models"><span v-for="model in run.models.slice(0, 3)" :key="model" class="mono">{{ model }}</span><span v-if="run.models.length > 3" class="muted">另 {{ run.models.length - 3 }} 个模型</span></div>
            <span class="key-name muted small"><KeyRound :size="13" />{{ keyName(run) }}{{ run.protocol ? ` · ${run.protocol}` : '' }}</span>
          </div>
          <div class="run-outcomes"><span class="badge" :class="run.status">{{ runLabels[run.status] }}</span> <span v-if="run.retry_progress" class="small muted">本轮补测 {{ run.retry_progress.completed }} / {{ run.retry_progress.total }}</span><span v-else class="small muted">{{ run.completed }} / {{ run.total }}</span>
            <span v-if="resultCountSummary(run.result_counts)" class="cell-sub" :class="{ difference: run.result_counts?.truncated }">{{ resultCountSummary(run.result_counts) }}</span>
          </div>
          <div class="history-actions">
            <button :id="`history-link-${run.id}`" class="text-button" :aria-label="`查看 ${run.id} 检测结果`" :disabled="deleting || loading" @click="openRun(run.id, $event)">查看结果<ArrowRight :size="15" /></button>
            <button class="icon-button danger-text" :disabled="isLive(run.status) || busy" :title="isLive(run.status) ? '在途任务不可删除' : '仅删除此条测试记录'" :aria-label="`删除测试记录 ${run.id}`" @click="requestDelete(run)"><Trash2 :size="15" /></button>
          </div>
        </article>
      </div>
      <div v-if="total" class="panel-footer history-footer">
        <span class="small muted">{{ pageStart }}–{{ pageEnd }} / {{ total }} 条 · 记录保存在本地</span>
        <div class="pagination" aria-label="历史分页">
          <button class="button small-button" :disabled="busy || offset === 0" @click="changePage(offset - pageSize)">上一页</button>
          <select class="small" aria-label="跳转页码" :disabled="busy" :value="offset" @change="changePage(Number(($event.target as HTMLSelectElement).value))"><option v-for="p in pageCount" :key="p" :value="(p - 1) * pageSize">{{ p }} / {{ pageCount }}</option></select>
          <button class="button small-button" :disabled="busy || offset + pageSize >= total" @click="changePage(offset + pageSize)">下一页</button>
        </div>
      </div>
    </section>
    <ModalDialog v-if="batchOpen && batch" :title="batchReport ? '批量删除未完成' : `删除所选的 ${batch.ids.length} 条测试记录？`" :busy="deleting" @close="closeBatch">
      <template v-if="batchReport">
        <p class="alert error" role="alert">{{ deleteError }}</p>
        <p>已保留待核实和未提交的选择。请先核对记录，再重新确认删除。</p>
        <details v-for="entry in breakdown" :key="entry.label" class="batch-detail"><summary>{{ entry.label }} · {{ entry.ids.length }} 条</summary><pre class="mono">{{ entry.ids.join('\n') || '无' }}</pre></details>
      </template>
      <template v-else>
        <p>记录及其回答、评分和作品将永久删除。连接和指纹库不受影响，在途任务会跳过。</p>
        <p class="muted">当前页 {{ batch.ids.length - batch.outside }} 条，其他页 {{ batch.outside }} 条。按此清单每批最多删除 500 条。</p>
        <ul class="batch-list"><li v-for="run in batch.examples" :key="run.id">{{ dateTime(run.created_at) }} · {{ keyName(run) }} · {{ run.models.join('、') }}</li></ul>
        <details class="batch-detail"><summary>核对全部 {{ batch.ids.length }} 个记录 ID</summary><pre class="mono">{{ batch.ids.join('\n') }}</pre></details>
      </template>
      <template #footer><button class="button" :disabled="deleting" @click="closeBatch">{{ batchReport ? '返回列表核对' : '取消' }}</button><button v-if="!batchReport" class="button danger" :disabled="deleting" @click="deleteSelected"><LoaderCircle v-if="deleting" :size="16" class="spin" />确认删除 {{ batch.ids.length }} 条</button></template>
    </ModalDialog>
    <ModalDialog v-if="deleteTarget" title="删除这条测试记录？" :busy="deleting" @close="closeDelete">
      <p>将删除本条记录及其结果，无法撤销。不会删除 API 密钥、指纹库或其他测试记录。</p>
      <dl class="confirmation-list"><div><dt>创建时间</dt><dd>{{ dateTime(deleteTarget.created_at) }}</dd></div><div><dt>测试连接</dt><dd>{{ keyName(deleteTarget) }}</dd></div><div><dt>模型</dt><dd>{{ deleteTarget.models.join('、') }}</dd></div><div><dt>记录</dt><dd class="mono">{{ deleteTarget.id }}</dd></div></dl>
      <div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div>
      <template #footer><button class="button" :disabled="deleting" @click="closeDelete">取消</button><button class="button danger" :disabled="deleting || isLive(deleteTarget.status)" @click="deleteRecord"><LoaderCircle v-if="deleting" :size="16" class="spin" />确认删除</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.history-view { --pad: var(--panel-pad, 18px); overflow-wrap: anywhere; }
.history-stats, .history-filters, .selection-summary, .history-footer, .pagination, .history-actions, .selection-actions, .select-page { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.history-stats { gap: 12px 24px; }
.history-filters { padding: var(--pad); background: linear-gradient(120deg, var(--primary-soft), transparent 70%); border-radius: var(--radius) var(--radius) 0 0; }
.history-filters .search-input { flex: 2 1 220px; max-width: none; }
.history-filters select { flex: 1 1 130px; min-width: 0; max-width: 100%; }
.history-filters select:first-of-type { flex-grow: 1.6; }
.history-message { padding: 10px var(--pad); border-top: 1px solid var(--border); margin: 0; }
.selection-summary { padding: 11px var(--pad); gap: 10px 16px; background: var(--surface-subtle); scroll-margin-top: 80px; }
.select-page, .run-check { cursor: pointer; min-height: 36px; }
.run-line { display: grid; align-items: center; gap: 16px; grid-template-columns: auto max-content minmax(0, 1.3fr) minmax(0, 1fr) auto; padding: 15px var(--pad); border-top: 1px solid var(--border); font-size: calc(13px * var(--font-scale, 1)); transition: background .18s; }
.run-line:hover { background: var(--surface-subtle); }
.run-line.chosen { background: color-mix(in srgb, var(--primary-soft) 65%, transparent); }
.run-check { display: flex; align-items: center; align-self: stretch; }
.run-time, .run-outcomes { font-variant-numeric: tabular-nums; }
.run-models, .run-outcomes, .history-models { min-width: 0; }
.history-models { font-weight: 550; }
.key-name { display: inline-flex; align-items: center; gap: 5px; margin-top: 4px; }
.key-name svg { flex: none; }
.history-actions { justify-content: flex-end; }
.compare-body { padding: var(--pad); border-block: 1px solid var(--border); }
.compare-body h2 { scroll-margin-top: 80px; }
.compare-body .table-wrap { max-height: 65vh; margin-top: 12px; }
.compare-table > thead { position: sticky; top: 0; z-index: 1; }
.compare-table, .basis-table { table-layout: fixed; }
.compare-table { width: max(100%, var(--matrix-width, 640px)); }
.compare-table :is(th, td) { white-space: normal; padding: 10px; vertical-align: top; }
.compare-table tbody > tr:nth-child(2) > td[colspan] { padding: 6px 0; border-bottom: 1px solid var(--border); }
.compare-table summary { position: sticky; left: 0; width: fit-content; max-width: min(70vw, 740px); padding: 6px 10px; cursor: pointer; }
.compare-table .basis-table { width: 100%; min-width: 0; }
.difference { color: var(--warning); }
.history-footer { justify-content: space-between; }
.pagination select { width: auto; min-width: 0; font-size: inherit; }
.batch-list { display: grid; gap: 6px; margin: 12px 0; padding: 0; list-style: none; font-size: calc(12px * var(--font-scale, 1)); }
.batch-list li { padding: 8px; border-radius: 6px; background: var(--surface-subtle); overflow-wrap: anywhere; }
.batch-detail { margin-block: 10px; }
.batch-detail summary { cursor: pointer; }
.batch-detail pre { max-height: 160px; overflow: auto; font-size: calc(12px * var(--font-scale, 1)); }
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
@media (max-width: 1180px) {
  .run-line { grid-template-columns: auto minmax(0, 1fr) auto; gap: 8px 12px; }
  .run-check { grid-row: 1 / 3; } .run-models { grid-column: 2; grid-row: 2; } .run-outcomes { text-align: right; max-width: 240px; }
  .run-time .cell-sub { display: inline; margin-left: 8px; }
}
@media (max-width: 640px) {
  .history-stats .refresh-group { flex-basis: 100%; margin-left: 0; justify-content: flex-end; }
  .history-filters :is(.search-input, select) { flex-basis: 100%; }
  .selection-actions { margin-left: 0; }
  .run-line { grid-template-columns: auto minmax(0, 1fr); }
  .run-outcomes, .history-actions { grid-column: 2; text-align: left; justify-content: flex-start; max-width: none; }
  .pagination { width: 100%; justify-content: space-between; gap: 6px; }
  .pagination select { flex: 1; padding-inline: 6px; }
  .pagination .button { padding-inline: 8px; }
}
</style>

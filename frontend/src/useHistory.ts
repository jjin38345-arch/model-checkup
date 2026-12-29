import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { api } from './api'
import type { RunDetail, RunQuery, RunSummary, TestResult } from './types'
import { displayStatus, errorMessage, isLive, number, outputLimit, resultEffort, resultOutcome, validScore } from './utils'

type HistoryLocation = { search: string; status: string; caseId: string; outcome: string; offset: number; top: number; id: string; anchor?: number }
let location: HistoryLocation | undefined
let session = 0

// 不持久化查询、选择或报告；使锁库前的所有待处理响应失效。
export function clearHistoryState() {
  location = undefined
  session++
}

const sourceLabels: Record<string, string> = { human: '人工评分', offline_rescore: '离线重判', rules: '规则判定', judge: '裁判参考' }
function conditions(run: RunDetail, item: TestResult) {
  const status = displayStatus(item)
  const limit = outputLimit(item, run.config)
  const source = item.score_source || (status === 'review' && validScore(item) ? 'human' : status === 'review' && item.judge?.model ? 'judge' : '')
  const values: Record<string, string | undefined> = {
    题目快照: item.case_hash,
    输出上限: limit == null ? undefined : `${number(limit)} tokens`,
    推理档位: resultEffort(item, run.config.reasoning_effort),
    协议: item.protocol || run.protocol || undefined,
    评分来源: source ? (sourceLabels[source] || source) : ['passed', 'failed'].includes(status) ? '自动判定' : '无评分',
    评分版本: item.scoring_version || run.scoring_version,
  }
  if (item.module === 'fingerprint') {
    values['指纹引擎'] = run.fingerprint_engine || item.fingerprint?.engine
    values['指纹库'] = typeof item.fingerprint?.version === 'string' ? item.fingerprint.version : run.fingerprint_version
    values['分词器'] = item.fingerprint?.tokenizer?.bank?.generated_at || (item.fingerprint?.tokenizer ? undefined : '无记录')
  }
  if (item.judge?.model) values['裁判'] = item.judge.model
  return values
}

// 只核对同一题同一轮，不用整份报告的通用上限替代实际请求额度。
export function compareCases(records: RunDetail[]) {
  const columns = records.flatMap(run => run.models.map(model => ({ run, model })))
  const tasks = new Map<string, { id: string; repeat: number; title: string }>()
  const key = (id: string, repeat: number) => JSON.stringify([id, repeat])
  const indexed = columns.map(({ run, model }) => {
    const items = new Map<string, TestResult>()
    for (const id of run.config.case_ids) {
      for (let repeat = 1; repeat <= run.config.repeats; repeat++) {
        const k = key(id, repeat)
        if (!tasks.has(k)) tasks.set(k, { id, repeat, title: id })
      }
    }
    for (const item of run.results) {
      if (item.model !== model) continue
      const repeat = item.repeat ?? 1
      const k = key(item.case_id, repeat)
      tasks.set(k, { id: item.case_id, repeat, title: item.title })
      items.set(k, item)
    }
    return items
  })
  const rows = [...tasks].map(([k, task]) => {
    const cells = columns.map(({ run }, i) => {
      const item = indexed[i]?.get(k)
      if (!item) return { title: run.config.case_ids.includes(task.id) && task.repeat <= run.config.repeats ? '未返回' : '未选择', values: null }
      const title = resultOutcome(item).title
      return { title, values: conditions(run, item) }
    })
    const fields = [...new Set(cells.flatMap(cell => Object.keys(cell.values || {})))]
    const differences = fields.filter(name => new Set(cells.map(cell => cell.values?.[name]).filter(Boolean)).size > 1)
    const missing = fields.filter(name => cells.some(cell => cell.values && !cell.values[name]))
    if (cells.some(cell => !cell.values)) missing.unshift('结果')
    return { ...task, cells, fields, differences, missing }
  })
  return { columns, rows }
}

type Batch = { ids: readonly string[]; outside: number; examples: RunSummary[] }
type BatchReport = { deleted: string[]; skipped: string[]; missing: string[]; uncertain: string[]; pending: string[] }
export function useHistory() {
  const epoch = session
  let disposed = false
  const current = () => !disposed && epoch === session
  let restore = location
  location = undefined
  const pageSize = 25
  const runs = shallowRef<RunSummary[]>([])
  const total = ref(0)
  const overallTotal = ref(0)
  const liveTotal = ref(0)
  const offset = ref(restore?.offset ?? 0)
  const search = ref(restore?.search || '')
  const status = ref(restore?.status || '')
  const caseId = ref(restore?.caseId || '')
  const outcome = ref(restore?.outcome || '')
  const hasFilters = computed(() => !!(search.value.trim() || status.value || caseId.value || outcome.value))
  function filters(): RunQuery {
    const query: RunQuery = { status: status.value, query: search.value.trim() }
    if (caseId.value) query.case_id = caseId.value
    if (outcome.value) query.outcome = outcome.value
    return query
  }
  function resetFilters() {
    search.value = status.value = caseId.value = outcome.value = ''
  }
  function remember(id: string, element?: HTMLElement | null) {
    if (!current()) return
    location = { id, top: window.scrollY || 0, anchor: element?.getBoundingClientRect().top, offset: offset.value,
      search: search.value, status: status.value, caseId: caseId.value, outcome: outcome.value }
  }

  const loading = ref(true)
  const selectingAll = ref(false)
  const error = ref('')
  const message = ref('')
  const selected = ref<string[]>([])
  const selectedSet = computed(() => new Set(selected.value))
  const selectionDetails = ref(new Map<string, RunSummary>())
  const comparison = shallowRef<RunDetail[]>([])
  const comparing = ref(false)
  const deleteTarget = ref<RunSummary | null>(null)
  const deleting = ref(false)
  const deleteError = ref('')
  const batch = shallowRef<Batch | null>(null)
  const batchOpen = computed(() => !!batch.value)
  const batchReport = shallowRef<BatchReport | null>(null)
  const busy = computed(() => loading.value || selectingAll.value || comparing.value || deleting.value || batchOpen.value || !!deleteTarget.value)
  const selectable = computed(() => runs.value.filter(run => !isLive(run.status)))
  const allSelected = computed(() => selectable.value.length > 0 && selectable.value.every(run => selectedSet.value.has(run.id)))
  const someSelected = computed(() => !allSelected.value && selectable.value.some(run => selectedSet.value.has(run.id)))
  const selectedRuns = computed(() => selected.value.map(id => selectionDetails.value.get(id)).filter((run): run is RunSummary => !!run))
  const selectedOutsidePage = computed(() => selected.value.length - runs.value.filter(run => selectedSet.value.has(run.id)).length)
  const pageStart = computed(() => total.value ? offset.value + 1 : 0)
  const pageEnd = computed(() => Math.min(offset.value + runs.value.length, total.value))
  const pageCount = computed(() => Math.max(1, Math.ceil(total.value / pageSize)))
  let loadGeneration = 0
  let selectionGeneration = 0
  let filterTimer: number | undefined
  let fetching = false

  function replaceSelection(ids: string[]) {
    selected.value = ids
    const set = selectedSet.value
    for (const id of selectionDetails.value.keys()) if (!set.has(id)) selectionDetails.value.delete(id)
    for (const run of runs.value) if (set.has(run.id)) selectionDetails.value.set(run.id, run)
    comparison.value = []
    message.value = ''
  }
  function clearSelection() {
    selectionGeneration++
    selectingAll.value = comparing.value = false
    replaceSelection([])
  }
  function toggleRun(run: RunSummary) {
    if (busy.value || isLive(run.status)) return
    replaceSelection(selectedSet.value.has(run.id) ? selected.value.filter(id => id !== run.id) : [...selected.value, run.id])
  }
  function toggleAll() {
    if (busy.value) return
    const ids = selectable.value.map(run => run.id)
    replaceSelection(allSelected.value ? selected.value.filter(id => !ids.includes(id)) : [...new Set([...selected.value, ...ids])])
  }
  async function selectAllFiltered() {
    if (!current() || busy.value || !total.value) return
    const own = ++selectionGeneration
    selectingAll.value = true; error.value = ''; message.value = ''
    try {
      const result = await api.runIds({ ...filters(), excludeLive: true })
      if (!current() || own !== selectionGeneration) return
      replaceSelection([...new Set(result.ids)])
      message.value = `已选 ${selected.value.length} 条，排队和运行中的任务除外。`
    } catch (e) { if (current() && own === selectionGeneration) error.value = errorMessage(e) }
    finally { if (own === selectionGeneration) selectingAll.value = false }
  }
  async function compare() {
    if (!current() || busy.value || selected.value.length < 2 || selected.value.length > 3) return
    const own = ++selectionGeneration
    comparing.value = true; error.value = ''; comparison.value = []
    try {
      const records = await Promise.all(selected.value.map(id => api.runSummary(id)))
      if (!current() || own !== selectionGeneration) return
      if (records.some(run => isLive(run.status))) throw new Error('在途任务尚不能比较，请等待完成后再试。')
      comparison.value = records
    } catch (e) { if (current() && own === selectionGeneration) error.value = errorMessage(e) }
    finally { if (own === selectionGeneration) comparing.value = false }
  }

  function requestBatch() {
    if (busy.value || !selected.value.length) return
    // 确认单是快照，后续循环、跨页数量与列表勾选状态无关。
    batch.value = { ids: Object.freeze([...new Set(selected.value)]), outside: selectedOutsidePage.value, examples: selectedRuns.value.slice(0, 6) }
    deleteError.value = ''; batchReport.value = null
  }
  function closeBatch() {
    if (deleting.value) return
    batch.value = null; batchReport.value = null; deleteError.value = ''
  }
  async function deleteSelected() {
    const target = batch.value
    if (!current() || !target || deleting.value || batchReport.value) return
    deleting.value = true; deleteError.value = ''; message.value = ''
    const report: BatchReport = { deleted: [], skipped: [], missing: [], uncertain: [], pending: [] }
    let start = 0
    try {
      for (; start < target.ids.length; start += 500) {
        const chunk = target.ids.slice(start, start + 500)
        const result = await api.deleteRuns(chunk)
        if (!current()) return
        const deleted = new Set(result.deleted)
        const skipped = new Set(result.skipped)
        for (const id of chunk) {
          if (deleted.has(id)) report.deleted.push(id)
          else if (skipped.has(id)) report.skipped.push(id)
          else report.missing.push(id)
        }
      }
      replaceSelection(report.skipped)
      batch.value = null
      message.value = `已删除 ${report.deleted.length} 条测试记录，跳过 ${report.skipped.length} 条在途任务，${report.missing.length} 条已不存在。`
      await load()
    } catch (e) {
      if (!current()) return
      // 网络中断时，已提交但未收到回执的一批不可假定为未执行。
      report.uncertain = target.ids.slice(start, start + 500)
      report.pending = target.ids.slice(start + 500)
      batchReport.value = report
      replaceSelection([...report.uncertain, ...report.pending])
      deleteError.value = `已删除 ${report.deleted.length} 条，${start ? '但后续批次失败' : '提交未完成'}：${errorMessage(e)}`
      await load()
    } finally { deleting.value = false }
  }
  function requestDelete(run: RunSummary) {
    if (busy.value || isLive(run.status)) return
    deleteTarget.value = run; deleteError.value = ''
  }
  function closeDelete() { if (!deleting.value) { deleteTarget.value = null; deleteError.value = '' } }
  async function deleteRecord() {
    const run = deleteTarget.value
    if (!current() || !run || deleting.value) return
    if (isLive(run.status) || runs.value.some(item => item.id === run.id && isLive(item.status))) {
      deleteError.value = '在途任务不能删除，请等待任务结束。'
      return
    }
    deleting.value = true; deleteError.value = ''; message.value = ''
    try {
      await api.deleteRun(run.id)
      if (!current()) return
      replaceSelection(selected.value.filter(id => id !== run.id))
      deleteTarget.value = null
      message.value = '已删除所选测试记录，连接和指纹库未改动。'
      await load()
    } catch (e) { if (current()) deleteError.value = errorMessage(e) }
    finally { deleting.value = false }
  }

  function changePage(nextOffset: number) {
    if (busy.value) return
    offset.value = Math.min((pageCount.value - 1) * pageSize, Math.max(0, nextOffset))
    void load(false, true)
  }
  async function load(quiet = false, pageChanged = false) {
    if (!current() || (quiet && (busy.value || fetching))) return
    clearTimeout(filterTimer)
    const own = ++loadGeneration
    fetching = true
    if (!quiet) loading.value = true
    error.value = ''
    try {
      const page = await api.runs({ limit: pageSize, offset: offset.value, ...filters() })
      if (!current() || own !== loadGeneration) return
      if (!page.items.length && page.total > 0 && offset.value >= page.total) {
        offset.value = Math.floor((page.total - 1) / pageSize) * pageSize
        await load(false, pageChanged)
        return
      }
      if (!page.total) offset.value = 0
      runs.value = page.items
      total.value = page.total; overallTotal.value = page.overall_total; liveTotal.value = page.live_total
      for (const run of runs.value) if (selectedSet.value.has(run.id)) selectionDetails.value.set(run.id, run)
      if (!restore && !pageChanged) return
      loading.value = false
      await nextTick()
      if (!current() || own !== loadGeneration) return
      if (restore) {
        const link = document.getElementById?.(`history-link-${restore.id}`)
        link?.focus({ preventScroll: true })
        const top = link && restore.anchor != null ? window.scrollY + link.getBoundingClientRect().top - restore.anchor : restore.top
        window.scrollTo?.({ top: Math.max(0, top) })
        restore = undefined
      } else {
        document.getElementById?.('history-list')?.focus()
        document.getElementById?.('history-list')?.scrollIntoView({ block: 'start' })
      }
    } catch (e) {
      if (!current() || own !== loadGeneration) return
      if (!quiet) { runs.value = []; total.value = 0 }
      error.value = errorMessage(e)
    } finally { if (own === loadGeneration) { loading.value = false; fetching = false } }
  }
  watch([search, status, caseId, outcome], () => {
    // 输入变化立即失效，而非等防抖计时器触发才使全选和列表失效。
    loadGeneration++; restore = undefined
    clearTimeout(filterTimer)
    clearSelection()
    offset.value = 0; runs.value = []; loading.value = true
    filterTimer = window.setTimeout(() => { void load() }, 250)
  }, { flush: 'sync' })
  onMounted(() => { void load() })
  onBeforeUnmount(() => {
    disposed = true; loadGeneration++; selectionGeneration++
    clearTimeout(filterTimer)
  })
  return { pageSize, runs, total, overallTotal, liveTotal, offset, search, status, caseId, outcome, hasFilters, resetFilters, remember,
    loading, busy, selectingAll, error, message, selected, selectedSet, selectedRuns, selectedOutsidePage, selectable, allSelected, someSelected,
    comparison, comparing, compare, toggleRun, toggleAll, clearSelection, selectAllFiltered, pageStart, pageEnd, pageCount, changePage, load,
    batch, batchOpen, batchReport, requestBatch, closeBatch, deleteSelected, deleting, deleteError, deleteTarget, requestDelete, closeDelete, deleteRecord }
}

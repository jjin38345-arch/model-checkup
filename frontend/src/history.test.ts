// @ts-nocheck
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, ssrContextKey } from 'vue'
import HistoryView from './components/HistoryView.vue'
import { api } from './api'
import { clearHistoryState, compareCases } from './useHistory'

vi.mock('./api', () => ({ api: { runs: vi.fn(), runIds: vi.fn(), deleteRuns: vi.fn(), deleteRun: vi.fn(), run: vi.fn(), runSummary: vi.fn() } }))
HistoryView.render = () => null
class Host {
  constructor(tag, text = '') { this.tag = tag; this.text = text; this.children = []; this.parent = null; this.props = {} }
  addEventListener() {}
  removeEventListener() {}
  getRootNode() { return document }
}
function insert(child, parent, anchor) { if (child.parent) remove(child); child.parent = parent; const i = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(i < 0 ? parent.children.length : i, 0, child) }
function remove(node) { const siblings = node.parent?.children; if (siblings) { const i = siblings.indexOf(node); if (i >= 0) siblings.splice(i, 1) } node.parent = null }
const renderer = createRenderer({ insert, remove, createElement: tag => new Host(tag), createText: text => new Host('#text', text), createComment: text => new Host('#comment', text), setText: (node, text) => { node.text = text }, setElementText: (node, text) => { node.children = []; node.text = text }, parentNode: node => node.parent, nextSibling: node => node.parent?.children[node.parent.children.indexOf(node) + 1] ?? null, patchProp: (node, key, old, value) => { node.props[key] = value }, querySelector: () => null, setScopeId: () => {}, insertStaticContent: () => { throw new Error('not used') } })
const mounted = []
const summary = id => ({ id, status: 'completed', created_at: '2026-01-01T00:00:00Z', models: [`model-${id}`], total: 1, completed: 1, profile_name: '合成连接' })
const page = (items, offset = 0, total = 60) => ({ items, total, overall_total: total, live_total: 0, limit: 25, offset })
function mount() {
  const root = new Host('root')
  const app = renderer.createApp({ render: () => h(HistoryView) })
  app.provide(ssrContextKey, { modules: new Set() })
  app.mount(root); mounted.push(app)
  return app._instance.subTree.component.setupState
}
async function settle() { for (let i = 0; i < 5; i++) { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() } }

beforeEach(() => {
  clearHistoryState()
  vi.resetAllMocks()
  vi.stubGlobal('document', { addEventListener: vi.fn(), removeEventListener: vi.fn(), hidden: false })
  vi.stubGlobal('window', globalThis)
  vi.stubGlobal('localStorage', { getItem: () => null, setItem: vi.fn() })
  api.runs.mockResolvedValue(page([summary('a'), summary('b')]))
  api.runIds.mockResolvedValue({ ids: ['a', 'b', 'other-page'], total: 3 })
})
afterEach(() => { for (const app of mounted.splice(0)) app.unmount(); vi.unstubAllGlobals() })

describe('历史分页与跨页选择', () => {
  it('当前页勾选立即保留摘要，翻页后仍保留选择并统计其他页', async () => {
    const state = mount(); await settle()
    expect(api.runs).toHaveBeenCalledWith({ limit: 25, offset: 0, status: '', query: '' })
    state.toggleRun(state.runs[0])
    expect(state.selected).toEqual(['a'])
    expect(state.selectedRuns.map(run => run.id)).toEqual(['a'])
    api.runs.mockResolvedValueOnce(page([summary('c')], 25))
    state.changePage(25); await settle()
    expect(state.selected).toEqual(['a'])
    expect(state.selectedOutsidePage).toBe(1)
    state.toggleRun(state.runs[0])
    expect(state.selected).toEqual(['a', 'c'])
    expect(state.selectedRuns.map(run => run.id).sort()).toEqual(['a', 'c'])
  })
  it('全选筛选结果通过 ID 接口包含未访问页，删除后只保留在途跳过项', async () => {
    const state = mount(); await settle()
    state.status = 'completed'; state.search = 'mock'; state.caseId = 'svg.pelican'; state.outcome = 'truncated'
    await state.load()
    await state.selectAllFiltered(); await settle()
    expect(api.runIds).toHaveBeenCalledWith({ status: 'completed', query: 'mock', case_id: 'svg.pelican', outcome: 'truncated', excludeLive: true })
    expect(state.selected).toEqual(['a', 'b', 'other-page'])
    expect(state.selectedOutsidePage).toBe(1)
    state.requestBatch()
    api.deleteRuns.mockResolvedValue({ deleted: ['a', 'other-page'], skipped: ['b'] })
    await state.deleteSelected(); await settle()
    expect(api.deleteRuns).toHaveBeenCalledWith(['a', 'b', 'other-page'])
    expect(state.selected).toEqual(['b'])
    expect(state.batchOpen).toBe(false)
  })
  it('全选超过 500 条时按批删除并汇总，不会一次提交超长 ID 列表', async () => {
    const state = mount(); await settle()
    const ids = Array.from({ length: 1200 }, (_, i) => `id-${i}`)
    api.runIds.mockResolvedValue({ ids, total: 1200 })
    await state.selectAllFiltered(); await settle()
    expect(state.selected).toHaveLength(1200)
    state.requestBatch()
    const chunks: string[][] = []
    api.deleteRuns.mockImplementation(async (batch: string[]) => { chunks.push(batch); return { deleted: batch, skipped: [] } })
    await state.deleteSelected(); await settle()
    expect(chunks.map(chunk => chunk.length)).toEqual([500, 500, 200])
    expect(chunks.flat()).toEqual(ids)
    expect(state.selected).toEqual([])
    expect(state.message).toContain('已删除 1200 条测试记录')
  })
  it('分批删除中途失败时保留未处理项、移除已处理项，并提示已删数量', async () => {
    const state = mount(); await settle()
    const ids = Array.from({ length: 1200 }, (_, i) => `id-${i}`)
    api.runIds.mockResolvedValue({ ids, total: 1200 })
    await state.selectAllFiltered(); await settle()
    state.requestBatch()
    api.deleteRuns.mockResolvedValueOnce({ deleted: ids.slice(0, 500), skipped: [] }).mockRejectedValueOnce(new Error('模拟网络中断'))
    await state.deleteSelected(); await settle()
    expect(api.deleteRuns).toHaveBeenCalledTimes(2)
    expect(state.selected).toHaveLength(700)
    expect(state.selected[0]).toBe('id-500')
    expect(state.deleteError).toContain('已删除 500 条，但后续批次失败')
    expect(state.batchOpen).toBe(true)
    expect(state.batchReport.uncertain).toEqual(ids.slice(500, 1000))
    expect(state.batchReport.pending).toEqual(ids.slice(1000))
    await state.deleteSelected()
    expect(api.deleteRuns).toHaveBeenCalledTimes(2)
  })
  it('自动刷新菜单支持方向键、Home/End、选择与 Esc 焦点返回', async () => {
    const state = mount(); await settle()
    const buttons = Array.from({ length: 4 }, () => ({ focus: vi.fn() }))
    const trigger = { focus: vi.fn() }
    state.menuPanel = { querySelectorAll: () => buttons }
    state.menuButton = trigger
    state.openAutoMenu(); await settle()
    expect(state.menuOpen).toBe(true); expect(buttons[0].focus).toHaveBeenCalledOnce()
    const event = key => ({ key, preventDefault: vi.fn(), stopPropagation: vi.fn() })
    state.onMenuKeydown(event('ArrowUp')); await settle()
    expect(state.activeMenuIndex).toBe(3); expect(buttons[3].focus).toHaveBeenCalledOnce()
    state.onMenuKeydown(event('Home')); await settle()
    expect(state.activeMenuIndex).toBe(0)
    state.onMenuKeydown(event('End')); await settle()
    expect(state.activeMenuIndex).toBe(3)
    state.setAutoRefresh(30); await settle()
    expect(state.autoRefresh).toBe(30); expect(state.menuOpen).toBe(false); expect(trigger.focus).toHaveBeenCalled()
    buttons.push({ focus: vi.fn() })
    state.onMenuTriggerKeydown(event('ArrowUp')); await settle()
    expect(state.activeMenuIndex).toBe(4); expect(buttons[4].focus).toHaveBeenCalledOnce()
    state.onMenuKeydown(event('Escape')); await settle()
    expect(state.menuOpen).toBe(false); expect(trigger.focus).toHaveBeenCalledTimes(2)
  })
  it('删除导致当前页越过末页时自动回到有效页', async () => {
    const state = mount(); await settle()
    // 构造“请求时仍在第 3 页，响应时总数已缩小”的服务端返回。
    api.runs.mockReset()
    state.offset = 50
    api.runs.mockResolvedValueOnce(page([], 50, 26)).mockResolvedValueOnce(page([summary('last')], 25, 26))
    await state.load(); await settle()
    expect(api.runs).toHaveBeenCalledTimes(2)
    expect(state.offset).toBe(25)
    expect(state.runs[0].id).toBe('last')
  })
})

describe('筛选与确认的并发边界', () => {
  it('防抖中旧全选返回不能覆盖新筛选、选择或比较', async () => {
    const state = mount(); await settle()
    let finish
    api.runIds.mockReturnValueOnce(new Promise(resolve => { finish = resolve }))
    const pending = state.selectAllFiltered()
    state.caseId = 'svg.pelican'; state.outcome = 'truncated'
    expect(state.selectingAll).toBe(false)
    await state.load()
    expect(api.runs).toHaveBeenLastCalledWith({ limit: 25, offset: 0, case_id: 'svg.pelican', outcome: 'truncated', query: '', status: '' })
    state.toggleRun(state.runs[0])
    finish({ ids: ['stale'], total: 1 }); await pending
    expect(state.selected).toEqual(['a'])
  })
  it('对话框冻结清单，迟到的选择变化和跨批变动不改变实际提交范围', async () => {
    const state = mount(); await settle()
    const ids = Array.from({ length: 1001 }, (_, i) => `report-${i}`)
    api.runIds.mockResolvedValue({ ids, total: 1001 })
    await state.selectAllFiltered()
    await state.deleteSelected()
    expect(api.deleteRuns).not.toHaveBeenCalled()
    state.requestBatch()
    const frozen = state.batch.ids
    expect(state.batch.outside).toBe(1001)
    state.selected = ['not-confirmed']
    api.deleteRuns.mockImplementation(async batch => {
      state.selected = []
      return { deleted: batch, skipped: [] }
    })
    await state.deleteSelected()
    expect(frozen).toEqual(ids)
    expect(api.deleteRuns.mock.calls.flatMap(([chunk]) => chunk)).toEqual(ids)
  })
  it('打开报告返回时恢复筛选页码和位置，锁库不回写旧视图', async () => {
    const state = mount(); await settle()
    state.search = 'mock'; state.status = 'completed'; state.outcome = 'truncated'
    state.caseId = 'svg.pelican'; state.offset = 25; await state.load()
    vi.stubGlobal('scrollY', 435); vi.stubGlobal('scrollTo', vi.fn())
    state.remember('a')
    mounted.pop().unmount()
    const restored = mount(); await settle()
    expect(restored.offset).toBe(25)
    expect(api.runs).toHaveBeenLastCalledWith({ limit: 25, offset: 25, status: 'completed', query: 'mock', case_id: 'svg.pelican', outcome: 'truncated' })
    expect(window.scrollTo).toHaveBeenCalledWith({ top: 435 })
    restored.remember('a'); clearHistoryState(); restored.remember('b')
    mounted.pop().unmount()
    const fresh = mount(); await settle()
    expect(fresh.search).toBe(''); expect(fresh.offset).toBe(0)
  })
  it('锁库停止后续批次，即使已发请求晚返回', async () => {
    const state = mount(); await settle()
    const ids = Array.from({ length: 600 }, (_, i) => `id-${i}`)
    api.runIds.mockResolvedValue({ ids, total: 600 })
    await state.selectAllFiltered(); state.requestBatch()
    api.deleteRuns.mockImplementation(async batch => { clearHistoryState(); return { deleted: batch, skipped: [] } })
    await state.deleteSelected()
    expect(api.deleteRuns).toHaveBeenCalledTimes(1)
  })
})

describe('轻量条件对比', () => {
  const detail = id => ({ ...summary(id), protocol: 'chat', scoring_version: 'rules-v3',
    config: { case_ids: ['svg.pelican'], repeats: 1, reasoning_effort: { [`model-${id}`]: 'high' } },
    results: [{ model: `model-${id}`, case_id: 'svg.pelican', case_hash: 'hash-a', title: '鹈鹕', module: 'svg',
      output_limit: 8192, score: 0, status: 'failed', display_status: 'truncated', reason: '回答达到输出上限，不能按完整答案判分', metrics: {} }],
  })
  it('对比仅读摘要；不同快照、上限、档位、评分来源及协议并排说明，不混排', async () => {
    const state = mount(); await settle()
    const a = detail('a'), b = detail('b')
    Object.assign(b.results[0], { status: 'review', display_status: 'review', score_source: 'human', score: 95, case_hash: 'hash-b', output_limit: 32768 })
    b.config.reasoning_effort = {}; b.protocol = 'responses'
    api.runSummary.mockResolvedValueOnce(a).mockResolvedValueOnce(b)
    state.toggleAll(); await state.compare()
    expect(api.runSummary.mock.calls).toEqual([['a'], ['b']]); expect(api.run).not.toHaveBeenCalled()
    const { rows } = compareCases(state.comparison)
    expect(rows[0].differences).toEqual(expect.arrayContaining(['题目快照', '输出上限', '推理档位', '协议', '评分来源']))
    expect(rows[0].cells[0].title).toContain('原判 0 分')
  })
  it('不使用通用上限推断旧结果；无关引擎版本不会影响普通题', () => {
    const a = detail('a'), b = detail('b')
    delete a.results[0].output_limit
    expect(compareCases([a, b]).rows[0].cells[0].values['输出上限']).toBe('8,192 tokens')
    for (const run of [a, b]) { run.config.case_ids = ['mock.case']; run.results[0].case_id = 'mock.case' }
    b.fingerprint_version = 'different'
    const [row] = compareCases([a, b]).rows
    expect(row.missing).toContain('输出上限')
    expect(row.differences).not.toContain('指纹库')
  })
})

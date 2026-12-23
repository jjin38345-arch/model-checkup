// @ts-nocheck
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, ssrContextKey } from 'vue'
import HistoryView from './components/HistoryView.vue'
import { api } from './api'

vi.mock('./api', () => ({ api: { runs: vi.fn(), runIds: vi.fn(), deleteRuns: vi.fn(), deleteRun: vi.fn(), run: vi.fn() } }))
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
    state.status = 'completed'; state.search = 'mock'
    await state.selectAllFiltered(); await settle()
    expect(api.runIds).toHaveBeenCalledWith({ status: 'completed', query: 'mock', excludeLive: true })
    expect(state.selected).toEqual(['a', 'b', 'other-page'])
    expect(state.selectedOutsidePage).toBe(1)
    state.batchOpen = true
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
    state.batchOpen = true
    api.deleteRuns.mockResolvedValueOnce({ deleted: ids.slice(0, 500), skipped: [] }).mockRejectedValueOnce(new Error('模拟网络中断'))
    await state.deleteSelected(); await settle()
    expect(api.deleteRuns).toHaveBeenCalledTimes(2)
    expect(state.selected).toHaveLength(700)
    expect(state.selected[0]).toBe('id-500')
    expect(state.deleteError).toContain('已删除 500 条，但后续批次失败')
    expect(state.batchOpen).toBe(true)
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
// @ts-nocheck
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, reactive } from 'vue'
import * as Vue from 'vue'
import { readFileSync } from 'node:fs'
import { parse, compileScript } from '@vue/compiler-sfc'
import { compile } from '@vue/compiler-dom'
import DashboardView from './components/DashboardView.vue'
import { api } from './api'
import { useService } from './useService'
import PulseDial from './components/ui/PulseDial.vue'
function compileView(component, source, id) {
  const { descriptor } = parse(source)
  const bindings = compileScript(descriptor, { id }).bindings
  const { code } = compile(descriptor.template.content, { mode: 'function', prefixIdentifiers: true, bindingMetadata: bindings })
  component.render = new Function('Vue', code)(Vue)
}
compileView(DashboardView, readFileSync(new URL('./components/DashboardView.vue', import.meta.url), 'utf8'), 'DashboardView')
compileView(PulseDial, readFileSync(new URL('./components/ui/PulseDial.vue', import.meta.url), 'utf8'), 'PulseDial')
vi.mock('./api', () => ({ api: { status: vi.fn(), runs: vi.fn(), schedules: vi.fn(), fingerprints: vi.fn(), dubias: vi.fn() } }))
class Host {
  constructor(tag, text = '') { this.tag = tag; this.text = text; this.children = []; this.parent = null; this.props = {}; this.listeners = {} }
  get tagName() { return this.tag.toUpperCase() }
  addEventListener(k, fn) { (this.listeners[k] ??= []).push(fn) }
  removeEventListener(k, fn) { this.listeners[k] = (this.listeners[k] ?? []).filter(x => x !== fn) }
  getAttribute(k) { return this.props[k] }
  setAttribute(k, v) { this.props[k] = v }
  getRootNode() { return document }
}
function insert(child, parent, anchor) { if (child.parent) remove(child); child.parent = parent; const i = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(i < 0 ? parent.children.length : i, 0, child) }
function remove(n) { const a = n.parent?.children; if (a) { const i = a.indexOf(n); if (i >= 0) a.splice(i, 1) } n.parent = null }
const renderer = createRenderer({ insert, remove, createElement: tag => new Host(tag), createText: t => new Host('#text', t), createComment: t => new Host('#comment', t), setText: (n, t) => { n.text = t }, setElementText: (n, t) => { n.children = []; n.text = t }, parentNode: n => n.parent, nextSibling: n => n.parent?.children[n.parent.children.indexOf(n) + 1] ?? null, patchProp: (n, k, old, v) => { n.props[k] = v }, querySelector: () => null, setScopeId: () => {}, insertStaticContent: (s, p, a) => { const n = new Host('#static', s); insert(n, p, a); return [n, n] } })
const mounted = []
function mount(initial = {}) {
  const props = reactive({
    profiles: [{ id: 'p1', name: '本地测试连接', protocol: 'chat', base_url: 'https://example.invalid', masked: 'sk-***', last_probe: { ok: true, model: 'mock-model', at: '2026-12-20T08:00:00Z' } }],
    catalog: { version: 'mock', modules: [], cases: [{ id: 'a', title: 'A', module: 'ability', description: '', estimated_input_tokens: 1, max_output_tokens: 10 }] },
    service: { lastSeen: Date.now(), checking: false, error: '' }, version: '0.8.0', ...initial,
  })
  const root = new Host('root')
  const app = renderer.createApp({ render: () => h(DashboardView, props) })
  app.provide(Vue.ssrContextKey, { modules: new Set() })
  app.mount(root); mounted.push(app)
  const state = app._instance.subTree.component.setupState
  return { root, props, state, app }
}
function all(root, tag) { return [root, ...root.children.flatMap(n => all(n, tag))].filter(n => !tag || n.tag === tag) }
function text(root) { return root.text + root.children.map(text).join('') }
async function settle() { for (let i = 0; i < 6; i++) { await new Promise(resolve => setTimeout(resolve, 0)); await nextTick() } }
const deferred = () => { let resolve, reject; const promise = new Promise((res, rej) => { resolve = res; reject = rej }); return { promise, resolve, reject } }
const runs = [
  { id: 'r1', status: 'completed', created_at: '2026-12-20T08:00:00Z', models: ['mock-one', 'mock-two', 'mock-three'], total: 8, completed: 8, profile_name: '本地测试连接' },
  { id: 'r2', status: 'running', created_at: '2026-12-21T08:00:00Z', models: ['mock-one'], total: 4, completed: 1, profile_name: '另一条连接' },
  { id: 'r3', status: 'interrupted', created_at: 'invalid', models: [], total: 0, completed: 0 },
]
const runPage = { items: runs, total: runs.length, overall_total: runs.length, live_total: 1, limit: 5, offset: 0 }
const emptyRunPage = { items: [], total: 0, overall_total: 0, live_total: 0, limit: 5, offset: 0 }
const schedules = [{ id: 's1', name: '每日检测', enabled: true, next_run_at: '2026-12-22T08:00:00Z', interval_minutes: 1440, max_results: 1 }, { id: 's2', name: '已暂停', enabled: false, next_run_at: '2026-12-21T09:00:00Z', interval_minutes: 60, max_results: 1 }]
const modeltrace = { active: 'mt-active', selected_engine: 'dubias', versions: [{ id: 'mt-active', models: 23, created_at: '2026-12-20T08:00:00Z', source: 'bundled', in_use: false, can_delete: false, report_count: 0 }] }
const dubias = { active: 'du-active', engine: 'dubias', versions: [{ id: 'du-active', models: 90, created_at: '2026-12-27T08:59:18.383Z', source: 'bundled', origin: 'bundled', in_use: false, can_delete: false, report_count: 0 }] }
beforeEach(() => {
  vi.resetAllMocks()
  vi.stubGlobal('document', Object.assign(new EventTarget(), { hidden: false }))
  api.runs.mockResolvedValue(runPage)
  api.schedules.mockResolvedValue(schedules)
  api.fingerprints.mockResolvedValue(modeltrace)
  api.dubias.mockResolvedValue(dubias)
})
afterEach(() => {
  for (const app of mounted.splice(0)) app.unmount()
  vi.useRealTimers()
  vi.unstubAllGlobals()
})
describe('概览数据与交互', () => {
  it('展示真实摘要，限制近期记录数量并按时间排序，不暴露连接密钥', async () => {
    const view = mount(); await settle()
    expect(api.runs).toHaveBeenCalledWith({ limit: 5 })
    expect(view.state.recentRuns.map(r => r.id)).toEqual(['r2', 'r1', 'r3'])
    expect(view.state.enabledSchedules.map(s => s.id)).toEqual(['s1'])
    expect(view.state.nextSchedule.id).toBe('s1')
    expect(text(view.root)).toContain('最近测试')
    expect(text(view.root)).toContain('mock-one、mock-two 等 3 个模型')
    expect(text(view.root)).toContain('1 / 4 项')
    expect(text(view.root)).not.toContain('sk-***')
    expect(text(view.root)).toContain('未记录模型')
    expect(text(view.root)).toContain('时间不可用')
    expect(all(view.root, 'span').filter(n => String(n.props.class).includes('badge running'))).toHaveLength(1)
    const rows = all(view.root, 'button').filter(n => String(n.props.class).includes('run-row'))
    expect(rows).toHaveLength(3)
    expect(rows.every(n => n.props['aria-label'] === undefined)).toBe(true)
    expect(text(rows[0])).toContain('另一条连接'); expect(text(rows[0])).toContain('1 / 4 项'); expect(text(rows[0])).toContain('mock-one')
    const progress = rows[0].children.find(n => String(n.props.class).includes('run-progress')).children.find(n => String(n.props.class).includes('progress-track'))
    expect(progress.props['aria-hidden']).toBe('true')
  })
  it('原报告已经全部返回时，仪表盘与最近记录按本轮补测的返回数推进', async () => {
    const retry = { ...runs[1], completed: 4, retry_progress: { completed: 1, total: 2 } }
    api.runs.mockResolvedValueOnce({ ...runPage, items: [retry] })
    const view = mount(); await settle()
    const hero = all(view.root, 'section').find(n => n.props.class === 'dashboard-hero')
    const row = all(view.root, 'button').find(n => n.props.class === 'run-row')
    for (const block of [hero, row]) {
      expect(text(block)).toContain('本轮补测 1 / 2 项')
      expect(text(block)).toContain('整份报告已返回 4 / 4 项')
    }
    expect(text(hero)).toContain('50%')
    const track = all(row, 'span').find(n => n.props.class === 'progress-track')
    expect(track.children[0].props.style.width).toBe('50%')
    api.runs.mockResolvedValueOnce({ ...runPage, items: [runs[0]], live_total: 0 })
    await view.state.refresh(); await nextTick()
    expect(text(view.root)).not.toContain('本轮补测')
    expect(text(view.root)).toContain('新建测试')
  })
  it('所选 Dubias 引擎展示 Dubias 的当前版本和模型数', async () => {
    const view = mount(); await settle()
    expect(view.state.fingerprintCard.label).toBe('版本 du-activ')
    expect(view.state.fingerprintCard.detail).toBe('Dubias · 90 个模型')
    expect(text(view.root)).toContain('版本 du-activ')
    api.fingerprints.mockResolvedValue({ ...modeltrace, selected_engine: 'modeltrace' }); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toBe('版本 mt-activ')
    expect(view.state.fingerprintCard.detail).toBe('ModelTrace · 23 个模型')
    expect(text(view.root)).toContain('ModelTrace · 23 个模型'); expect(view.state.fingerprintLabel('db-fcb574e118f6ed1a5d60594284125d9fa9c69ff1dc286b7b94fd7bf162646fd2')).toBe('版本 fcb574e1')
    api.fingerprints.mockResolvedValue({ ...modeltrace, selected_engine: 'both' }); api.dubias.mockResolvedValue(dubias); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toContain('Dubias · 版本 du-activ')
    expect(view.state.fingerprintCard.label).toContain('ModelTrace · 版本 mt-activ')
    expect(view.state.fingerprintCard.label.match(/Dubias · /g)).toHaveLength(1)
    expect(view.state.fingerprintCard.detail).toBe('Dubias · 90 个模型 / ModelTrace · 23 个模型')
    api.dubias.mockRejectedValueOnce(new Error('Dubias 读取失败')); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toContain('Dubias · 暂不可用'); expect(view.state.fingerprintCard.label).toContain('ModelTrace · 版本 mt-activ')
    api.dubias.mockResolvedValue(dubias); api.fingerprints.mockResolvedValue({ ...modeltrace, selected_engine: 'dubias' }); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toBe('版本 du-activ')
    api.dubias.mockRejectedValueOnce(new Error('Dubias 读取失败')); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toBe('暂不可用'); expect(view.state.fingerprintCard.detail).toBe('Dubias 读取失败')
    api.dubias.mockResolvedValue(dubias); api.fingerprints.mockResolvedValue({ ...modeltrace, selected_engine: 'modeltrace' }); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toBe('版本 mt-activ')
    api.fingerprints.mockRejectedValue(new Error('ModelTrace 读取失败')); await view.state.refresh(); await settle()
    expect(view.state.fingerprintCard.label).toBe('暂不可用')
    expect(view.state.fingerprintCard.detail).toBe('ModelTrace 读取失败')
    expect(text(view.root)).not.toContain('当前指纹库未提供')
  })
  it('单项失败可独立重试，不丢失成功数据，刷新期间旧响应不覆盖新状态', async () => {
    api.runs.mockResolvedValueOnce(runPage)
    const old = deferred(); const fresh = deferred(); api.runs.mockReturnValueOnce(old.promise).mockReturnValueOnce(fresh.promise)
    api.schedules.mockRejectedValue(new Error('计划暂不可用')); api.fingerprints.mockRejectedValue(new Error('指纹暂不可用')); api.dubias.mockRejectedValue(new Error('Dubias 暂不可用'))
    const view = mount(); await settle()
    expect(text(view.root)).toContain('计划暂不可用'); expect(text(view.root)).toContain('指纹暂不可用')
    expect(text(view.root)).not.toContain('du-active'); expect(text(view.root)).not.toContain('mt-active')
    expect(view.state.fingerprintCard.label).toBe('暂不可用')
    expect(all(view.root, 'div').find(n => n.props.role === 'alert' && String(n.props.class).includes('dashboard-side-body'))).toBeTruthy()
    expect(text(view.root)).toContain('计划数据暂不可用')
    expect(view.state.recentRuns.map(r => r.id)).toEqual(['r2', 'r1', 'r3'])
    const first = view.state.refresh(); await settle(); const second = view.state.refresh(); await settle()
    fresh.resolve(runPage); old.resolve(emptyRunPage); await first; await second; await settle()
    expect(view.state.recentRuns.map(r => r.id)).toEqual(['r2', 'r1', 'r3'])
    expect(view.state.loading).toBe(false)
  })
  it('刷新失败保留旧摘要，卸载后忽略迟到响应', async () => {
    const view = mount(); await settle()
    api.runs.mockRejectedValue(new Error('runs offline')); await view.state.refresh(); await settle()
    expect(view.state.recentRuns.map(r => r.id)).toEqual(['r2', 'r1', 'r3']); expect(text(view.root)).toContain('runs offline')
    const pending = deferred(); api.runs.mockReturnValue(pending.promise); const request = view.state.refresh(); await settle(); view.app.unmount(); mounted.splice(mounted.indexOf(view.app), 1); pending.resolve(emptyRunPage); await request; await settle()
    expect(view.state.recentRuns).toHaveLength(3)
  })
  it('空态只在已配置时提供新建，首次添加直接打开连接表单', async () => {
    api.runs.mockResolvedValue(emptyRunPage); api.schedules.mockResolvedValue([])
    const clicks = []
    const view = mount({
      onStart: () => clicks.push('start'), onAdd: () => clicks.push('add'), onSchedules: () => clicks.push('schedules'),
      onHistory: () => clicks.push('history'), onProfiles: () => clicks.push('profiles'), onFingerprints: () => clicks.push('fingerprints'),
    })
    await settle()
    expect(text(view.root)).toContain('还没有测试记录'); expect(text(view.root)).toContain('暂无启用计划')
    const click = label => all(view.root, 'button').find(b => text(b).includes(label)).props.onClick()
    click('新建测试'); click('全部记录'); click('管理计划'); click('连接管理'); click('当前指纹库')
    view.props.profiles = []; await nextTick()
    expect(text(view.root)).not.toContain('新建测试')
    click('添加连接')
    expect(clicks).toEqual(['start', 'history', 'schedules', 'profiles', 'fingerprints', 'add'])
    view.props.profilesUnavailable = true; await nextTick()
    expect(text(view.root)).not.toContain('添加连接')
  })
  it('补测报告不在最近五条时另查进行中或排队摘要，不读完整回答', async () => {
    const active = { ...runs[1], id: 'retry', status: 'queued', completed: 4, retry_progress: { completed: 0, total: 2 } }
    api.runs.mockResolvedValueOnce({ ...runPage, items: [runs[0]] })
      .mockResolvedValueOnce({ ...emptyRunPage, live_total: 1 })
      .mockResolvedValueOnce({ ...runPage, items: [active] })
    const onOpenRun = vi.fn()
    const view = mount({ onOpenRun }); await settle()
    expect(api.runs.mock.calls).toEqual([[{ limit: 5 }], [{ limit: 1, status: 'running' }], [{ limit: 1, status: 'queued' }]])
    expect(text(view.root)).toContain('排队中')
    expect(text(view.root)).toContain('本轮补测 0 / 2 项')
    expect(text(view.root)).toContain('整份报告已返回 4 / 4 项')
    all(view.root, 'button').find(b => text(b).includes('继续查看')).props.onClick()
    expect(onOpenRun).toHaveBeenCalledWith('retry')
    expect(view.state.recentRuns).toHaveLength(1)
    const lookup = deferred()
    api.runs.mockResolvedValueOnce({ ...runPage, items: [runs[0]] }).mockReturnValueOnce(lookup.promise)
    const pending = view.state.refresh(); await settle()
    expect(text(view.root)).toContain('继续查看')
    expect(text(view.root)).not.toContain('新建测试')
    lookup.resolve({ ...runPage, items: [runs[1]] }); await pending; await nextTick()
    expect(view.state.liveRun.id).toBe('r2')
  })
  it('待确认计划和归档计划不会被预报为即将执行，截断与请求错误直达来源记录', async () => {
    api.schedules.mockResolvedValue([{ ...schedules[0], needs_confirmation: true }, { ...schedules[1], enabled: true, deleted_at: '2026-12-26' }])
    api.runs.mockResolvedValue({ ...runPage, live_total: 0, items: [{ ...runs[0], result_counts: { truncated: 2, error: 1, review: 1 } }] })
    const onOpenRun = vi.fn()
    const view = mount({ onOpenRun }); await settle()
    expect(view.state.nextSchedule).toBeUndefined()
    expect(text(view.root)).toContain('1 个计划待重新确认')
    const action = all(view.root, 'button').find(b => text(b).includes('2 项截断'))
    expect(text(action)).toContain('1 项请求错误'); expect(text(action)).toContain('1 项待评审')
    action.props.onClick(); expect(onOpenRun).toHaveBeenCalledWith('r1')
  })
  it('引擎选择未知时不猜当前指纹库，指纹库慢响应不阻止运行进度刷新', async () => {
    vi.useFakeTimers()
    const pending = deferred()
    api.fingerprints.mockReturnValueOnce(pending.promise)
    const view = mount(); await vi.advanceTimersByTimeAsync(0)
    api.runs.mockResolvedValueOnce({ ...runPage, items: [{ ...runs[1], completed: 2 }] })
    await vi.advanceTimersByTimeAsync(4000)
    expect(text(view.root)).toContain('已返回 2 / 4 项')
    pending.reject(new Error('当前引擎读取失败')); await vi.advanceTimersByTimeAsync(0)
    expect(text(view.root)).toContain('当前引擎读取失败')
    expect(text(view.root)).not.toContain('Dubias · 90 个模型')
  })
  it('可见时跟踪进度，隐藏时暂停；网络异常标明旧数据，恢复时重新读取', async () => {
    vi.useFakeTimers()
    const view = mount(); await vi.advanceTimersByTimeAsync(0)
    expect(text(view.root)).toContain('已返回 1 / 4 项')
    expect(text(view.root)).toContain('已连接')
    api.runs.mockResolvedValueOnce({ ...runPage, items: [{ ...runs[1], completed: 3 }] })
    await vi.advanceTimersByTimeAsync(4000)
    expect(text(view.root)).toContain('已返回 3 / 4 项')
    expect(api.fingerprints).toHaveBeenCalledTimes(1)
    document.hidden = true; document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(40_000)
    expect(api.runs).toHaveBeenCalledTimes(2)
    document.hidden = false; document.dispatchEvent(new Event('visibilitychange'))
    await vi.advanceTimersByTimeAsync(0)
    expect(api.runs).toHaveBeenCalledTimes(3)
    view.props.service.error = '无法连接本地服务'; await nextTick()
    expect(text(view.root)).not.toContain('已连接'); expect(text(view.root)).toContain('上次同步')
    api.runs.mockResolvedValue(emptyRunPage)
    view.props.service.error = ''; await vi.advanceTimersByTimeAsync(0)
    expect(text(view.root)).toContain('新建测试')
  })
})

describe('本地服务探测', () => {
  it('非法状态不是有效心跳，不改变现有会话', async () => {
    const onStatus = vi.fn()
    let health
    const app = renderer.createApp({ setup() { health = useService(onStatus); return () => null } })
    app.mount(new Host('root')); mounted.push(app)
    health.start()
    const lastSeen = health.service.lastSeen
    api.status.mockResolvedValueOnce({ version: '0.8.0' })
    await health.check()
    expect(health.service.error).toContain('状态不完整')
    expect(health.service.lastSeen).toBe(lastSeen)
    expect(onStatus).not.toHaveBeenCalled()
  })
  it('失败不误锁，恢复后通知真实会话状态；锁库取消未完成请求并忽略迟到结果', async () => {
    vi.useFakeTimers()
    const onStatus = vi.fn()
    let health
    const app = renderer.createApp({ setup() { health = useService(onStatus); return () => null } })
    app.mount(new Host('root')); mounted.push(app)
    health.start()
    api.status.mockRejectedValueOnce(new Error('服务不可用'))
    await vi.advanceTimersByTimeAsync(20_000)
    expect(health.service.error).toBe('服务不可用'); expect(onStatus).not.toHaveBeenCalled()
    const locked = { configured: true, unlocked: false, version: '0.8.0' }
    api.status.mockResolvedValueOnce(locked)
    await vi.advanceTimersByTimeAsync(8000)
    expect(health.service.error).toBe(''); expect(onStatus).toHaveBeenCalledWith(locked)
    const late = deferred(); api.status.mockReturnValueOnce(late.promise)
    const pending = health.check(); await health.check()
    expect(api.status).toHaveBeenCalledTimes(3)
    health.stop()
    expect(api.status.mock.calls[2][0].aborted).toBe(true)
    late.resolve({ ...locked, unlocked: true }); await pending; await vi.advanceTimersByTimeAsync(30_000)
    expect(health.service.lastSeen).toBeNull(); expect(onStatus).toHaveBeenCalledTimes(1)
    expect(api.status).toHaveBeenCalledTimes(3)
  })
})

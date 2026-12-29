// @ts-nocheck
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, reactive } from 'vue'
import RunBuilder from './components/RunBuilder.vue'
import BudgetPanel from './components/BudgetPanel.vue'
import TestPresets from './components/TestPresets.vue'
import { api, newRequestId } from './api'
import * as Vue from 'vue'
import { readFileSync } from 'node:fs'
import { parse, compileScript } from '@vue/compiler-sfc'
import { compile } from '@vue/compiler-dom'
import EffortSelect from './components/EffortSelect.vue'
import ModalDialog from './components/ModalDialog.vue'
for (const [component,name] of [[RunBuilder,'RunBuilder'], [BudgetPanel,'BudgetPanel'], [TestPresets,'TestPresets'], [EffortSelect,'EffortSelect'], [ModalDialog,'ModalDialog']]) {
 const {descriptor}=parse(readFileSync(new URL('./components/'+name+'.vue',import.meta.url),'utf8'))
 const bindings=compileScript(descriptor,{id:name}).bindings
 const {code}=compile(descriptor.template.content,{mode:'function',prefixIdentifiers:true,bindingMetadata:bindings})
 component.render=new Function('Vue',code)(Vue)
}
vi.mock('./api', () => ({
  newRequestId: vi.fn(),
  api: { effortLevels: vi.fn(), preview: vi.fn(), createRun: vi.fn(), refreshModels: vi.fn(),
    presets: vi.fn(), savePreset: vi.fn(), renamePreset: vi.fn(), deletePreset: vi.fn(), setCaseTimeout: vi.fn() },
}))
class Host {
  constructor(tag, text = '') { this.tag = tag; this.text = text; this.children = []; this.parent = null; this.props = {}; this.listeners = {}; this.selected = false; this.checked = false }
  get tagName() { return this.tag.toUpperCase() }
  get options() { return this.children.filter(n => n.tag === 'option') }
  get selectedIndex() { return this.options.findIndex(n => n.selected) }
  set selectedIndex(v) { this.options.forEach((n,i) => {n.selected = i === v}) }
  get multiple() { return !!this.props.multiple }
  get value() { return this.tag === 'select' ? this.options.find(n => n.selected)?._value : this._value }
  set value(v) { this._value = v }
  addEventListener(k, fn) { (this.listeners[k] ??= []).push(fn) }
  removeEventListener(k,fn) { this.listeners[k] = (this.listeners[k] ?? []).filter(x=>x!==fn) }
  getAttribute(k) { return this.props[k] }
  getRootNode() { return document }
  setAttribute(k,v) { this.props[k] = v }
  removeAttribute(k) { delete this.props[k] }
  showModal() { this.open = true }
  close() { this.open = false }
}
function insert(child,parent,anchor) { if (child.parent) remove(child); child.parent=parent; const i=anchor?parent.children.indexOf(anchor):-1; parent.children.splice(i < 0 ? parent.children.length : i,0,child) }
function remove(n) { const a=n.parent?.children; if(a){const i=a.indexOf(n);if(i>=0)a.splice(i,1)} n.parent=null }
const renderer=createRenderer({insert,remove,createElement:tag=>new Host(tag),createText:t=>new Host('#text',t),createComment:t=>new Host('#comment',t),setText:(n,t)=>{n.text=t},setElementText:(n,t)=>{n.children=[];n.text=t},parentNode:n=>n.parent,nextSibling:n=>n.parent?.children[n.parent.children.indexOf(n)+1]??null,patchProp:(n,k,old,v)=>{n.props[k]=v;if(k==='value')n._value=v;if(k==='checked')n.checked=v},querySelector:()=>null,setScopeId:()=>{},insertStaticContent:(s,p,a)=>{const n=new Host('#static',s);insert(n,p,a);return [n,n]}})
const mounted=[]
function mount(component,initial) { const props=reactive(initial);const root=new Host('root');const app=renderer.createApp({render:()=>h(component,props)});app.provide(Vue.ssrContextKey,{modules:new Set()});app.mount(root);mounted.push(app);return {root,props,get state(){return app._instance.subTree.component.setupState}} }
function all(root,tag) { return [root,...root.children.flatMap(n=>all(n,tag))].filter(n=>!tag||n.tag===tag) }
function text(root) { return root.text+root.children.map(text).join('') }
async function settle(){for(let i=0;i<4;i++){await Promise.resolve();await nextTick()}}
async function change(el,value) { el.options.forEach(o=>o.selected=o._value===value);for(const fn of el.listeners.change??[])fn({target:el});await settle() }
const table={levels:['none','minimal','low','medium','high','xhigh','max'],messages:['low','medium','high','xhigh','max'],labels:{},models:{'gpt-6.3-astra':['max','xhigh','high','medium','low']}}
const model='OpenAI/GPT-6.3-ASTRA:free'
const profile = { id: 'p1', name: 'one', protocol: 'chat', base_url: 'https://example.com', masked: 'mock', connection_version: 'main-v1' }
const judgeProfile = { id: 'p2', name: 'two', protocol: 'messages', base_url: 'https://judge.example.com', masked: 'mock2', connection_version: 'judge-v1' }
const preview = { profile, judge_profile: null, requests: 1, worst_requests: 2, max_output_tokens: 32768, estimated_input_tokens: 20, warnings: [],
  revision: 'preview-v1', case_limits: { 'svg.pelican': 32768 }, worst_output_tokens: 65536 }
function initial(protocol = 'chat') {
  const fetched_at = '2026-12-18T01:00:00Z'
  return { loading: false, profiles: [
    { ...profile, protocol, model_cache: { models: [model, 'unknown', '__proto__'], fetched_at } },
    { ...judgeProfile, model_cache: { models: [model], fetched_at } },
  ], catalog: { version: 'mock', modules: [{ id: 'svg', name: '作品' }], cases: [
    { id: 'svg.pelican', title: '鹈鹕', module: 'svg', manual: true, estimated_input_tokens: 1, max_output_tokens: 2048 },
  ] } }
}
async function builder(protocol='chat'){const view=mount(RunBuilder,initial(protocol));await settle();view.state.selectedModels=[model];view.state.caseIds=['svg.pelican'];await settle();return view}
function picker(view,name=model){return all(view.root,'select').find(n=>n.props['aria-label']===name+' 的推理档位')}
beforeEach(() => {
  vi.resetAllMocks()
  const Doc = class {}; const doc = new Doc(); doc.activeElement = null
  vi.stubGlobal('Document', Doc); vi.stubGlobal('ShadowRoot', class {}); vi.stubGlobal('document', doc)
  vi.stubGlobal('window', {location:{origin:'http://mock.local'}, addEventListener:vi.fn(), removeEventListener:vi.fn()})
  api.effortLevels.mockResolvedValue(table)
  api.preview.mockResolvedValue(preview)
  api.presets.mockResolvedValue([])
  api.createRun.mockResolvedValue({id:'made'})
  newRequestId.mockReturnValue('idempotency-key')
})
afterEach(()=>{for(const app of mounted.splice(0))app.unmount();vi.unstubAllGlobals()})
describe('预估配置快照一致性', () => {
  it('参数在预估等待期间变化时丢弃旧响应；新预估与确认及实际提交一致', async () => {
    const view = await builder()
    await change(picker(view), 'high')
    view.state.watermarkMode = 'custom'
    view.state.watermarkValue = 'OLD123'
    let resolveOld
    api.preview.mockReturnValue(new Promise(resolve => { resolveOld = resolve }))
    const oldRequest = view.state.showPreview()
    await settle()
    await change(picker(view), 'low')
    view.state.watermarkValue = 'NEW456'
    await settle()
    expect(view.state.preview).toBeNull()
    expect(view.state.pending).toBeNull()
    expect(view.state.confirmed).toBe(false)
    expect(view.state.busy).toBe(false)
    resolveOld(preview)
    await oldRequest
    await settle()
    expect(view.state.preview).toBeNull()
    expect(view.state.pending).toBeNull()
    expect(view.state.busy).toBe(false)
    api.preview.mockResolvedValue(preview)
    await view.state.showPreview()
    await settle()
    const submitted = view.state.pending
    expect(submitted.reasoning_effort).toEqual({[model]: 'low'})
    expect(submitted.watermark).toEqual({mode: 'custom', value: 'NEW456'})
    const dialog = all(view.root, 'dialog')[0]
    expect(text(dialog)).toContain('low')
    expect(text(dialog)).toContain('NEW456')
    expect(text(dialog)).not.toContain('OLD123')
    view.state.confirmed = true
    await view.state.start()
    expect(api.preview.mock.calls.at(-1)[0]).toEqual(api.createRun.mock.calls[0][0])
    expect(api.createRun.mock.calls[0][0]).toEqual(submitted)
  })
  it('配置变化后的迟到错误不显示，旧请求finally不清除新预估busy状态', async () => {
    const view = await builder()
    let rejectOld
    api.preview.mockReturnValue(new Promise((_, reject) => { rejectOld = reject }))
    const oldRequest = view.state.showPreview()
    await settle()
    view.state.repeats = 2
    await settle()
    let resolveNew
    api.preview.mockReturnValue(new Promise(resolve => { resolveNew = resolve }))
    const newRequest = view.state.showPreview()
    await settle()
    rejectOld(new Error('stale preview failure'))
    await oldRequest
    await settle()
    expect(view.state.error).toBe('')
    expect(view.state.busy).toBe(true)
    resolveNew(preview)
    await newRequest
    await settle()
    expect(view.state.busy).toBe(false)
    expect(view.state.pending.repeats).toBe(2)
  })
  it('已显示的确认配置变化后关闭旧确认并重置同意状态', async () => {
    const view = await builder()
    await change(picker(view), 'high')
    view.state.watermarkMode = 'custom'
    view.state.watermarkValue = 'FIRST1'
    await view.state.showPreview()
    await settle()
    view.state.confirmed = true
    expect(all(view.root, 'dialog')).toHaveLength(1)
    view.state.watermarkValue = 'SECOND2'
    await settle()
    expect(view.state.pending).toBeNull()
    expect(view.state.preview).toBeNull()
    expect(view.state.confirmed).toBe(false)
    expect(all(view.root, 'dialog')).toHaveLength(0)
  })
  it('默认档位和随机水印在确认中说明真实提交方式', async () => {
    const view = await builder()
    await view.state.showPreview()
    await settle()
    expect(view.state.pending.reasoning_effort).toBeUndefined()
    expect(text(all(view.root, 'dialog')[0])).toContain('默认（不指定）')
    expect(view.state.pending.watermark).toEqual({mode: 'random', value: ''})
    expect(text(all(view.root, 'dialog')[0])).toContain('每次随机生成')
  })
  it.each([
    ['repeats', 2], ['maxOutput', 4096], ['pelicanLimit', 16384], ['concurrency', 2], ['contextSize', 8192],
    ['profileId', 'p2'], ['selectedModels', ['mock-other']], ['caseIds', ['ability.candy']], ['judgeEnabled', true],
  ])('有效字段 %s 变化会同步作废旧确认', async (key, value) => {
    const view = await builder()
    await view.state.showPreview()
    view.state.confirmed = true
    view.state[key] = value
    expect(view.state.pending).toBeNull()
    expect(view.state.preview).toBeNull()
    expect(view.state.confirmed).toBe(false)
    await settle()
  })
  it('无关编辑不会使有效配置相同的确认无故失效', async () => {
    const view = await builder()
    await view.state.showPreview()
    view.state.modelSearch = 'test'
    view.state.reasoningEfforts['unselected-model'] = 'high'
    view.state.watermarkValue = 'unused-in-random-mode'
    await settle()
    expect(view.state.pending).not.toBeNull()
    expect(view.state.preview).not.toBeNull()
  })
  it('同一密钥切换协议后作废待确认配置', async () => {
    const view = await builder()
    await change(picker(view), 'high')
    await view.state.showPreview()
    view.props.profiles[0].protocol = 'messages'
    expect(view.state.pending).toBeNull()
    await settle()
    expect(view.state.preview).toBeNull()
  })
})

describe('推理档位参考缺失与输出上限文案', () => {
  it('档位参考尚未加载时切到 messages 协议不会清空已选档位', async () => {
    const view = await builder()
    await change(picker(view), 'high')
    expect(view.state.reasoningEfforts[model]).toBe('high')
    api.effortLevels.mockResolvedValueOnce(null)
    view.state.effortLevels = null
    await settle()
    view.props.profiles[0].protocol = 'messages'
    await settle()
    expect(view.state.reasoningEfforts[model]).toBe('high')
  })
  it('确认框说明输出合计按基础请求估算而非每项上限', async () => {
    const view = await builder()
    await view.state.showPreview()
    await settle()
    expect(text(view.root)).toContain('输出合计上限（按基础请求）')
    expect(text(view.root)).not.toContain('最大输出 tokens')
  })
})

const pelican = 'svg.pelican'
function savedConfig(extra = {}) {
  return { profile_id: 'p1', models: [model], case_ids: [pelican], repeats: 1, concurrency: 1,
    context_size: 4096, max_output_tokens: 2048, ...extra }
}
function preset(config = savedConfig()) {
  return { id: 'one', config, name: '日常检测', updated_at: '2026-12-01T09:00:00Z' }
}
function draft(config = savedConfig()) { return { runId: 'original', resultId: 'answer', config } }

function enableJudge(view) {
  view.state.judgeEnabled = true
  view.state.judgeProfile = judgeProfile.id
  view.state.judgeModel = model
}

describe('预览连接快照与本机的一致性', () => {
  it.each(['profile', 'judge_profile'])('%s 快照缺失或任一身份字段不同均拒绝确认', async role => {
    const view = await builder()
    enableJudge(view)
    const both = { ...preview, judge_profile: judgeProfile }
    const expected = both[role]
    const changed = Object.keys(expected).map(field => ({ ...expected, [field]: expected[field] + '-new' }))
    for (const snapshot of [null, undefined, ...changed]) {
      api.preview.mockResolvedValueOnce({ ...both, [role]: snapshot })
      await view.state.showPreview()
      expect(view.state.error).toContain(role === 'profile' ? '测试连接' : '裁判连接')
      expect(view.state.error).toContain('刷新连接')
      expect(view.state.preview).toBeNull()
      expect(view.state.pending).toBeNull()
      expect(view.state.busy).toBe(false)
    }
    await settle()
    expect(all(view.root, 'dialog')).toHaveLength(0)
    expect(newRequestId).not.toHaveBeenCalled()
    view.state.confirmed = true
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
  })
  it('未启用却收到裁判时也拦截，刷新只重载本机连接', async () => {
    const refresh = vi.fn()
    const view = mount(RunBuilder, { ...initial(), onModelsChanged: refresh })
    view.state.selectedModels = [model]
    view.state.caseIds = [pelican]
    api.preview.mockResolvedValueOnce({ ...preview, judge_profile: judgeProfile })
    await view.state.showPreview()
    await settle()
    all(view.root, 'button').find(n => text(n).includes('刷新连接')).props.onClick()
    expect(refresh).toHaveBeenCalledTimes(1)
    expect(api.refreshModels).not.toHaveBeenCalled()
    expect(view.state.preview).toBeNull()
  })
  it('确认框显示两端名称、协议、地址，不展示内部字段；旧连接的空版本等价', async () => {
    const view = await builder()
    enableJudge(view)
    delete view.props.profiles[0].connection_version
    api.preview.mockResolvedValueOnce({ ...preview, profile: { ...profile, connection_version: null, key: 'private-test' },
      judge_profile: { ...judgeProfile, key: 'private-judge' } })
    await view.state.showPreview()
    await settle()
    const dialog = text(all(view.root, 'dialog')[0])
    for (const p of [profile, judgeProfile]) {
      expect(dialog).toContain(`${p.name} · ${p.protocol}`)
      expect(dialog).toContain(p.base_url)
      expect(dialog).not.toContain(p.connection_version)
    }
    expect(dialog).not.toContain('private-')
    view.state.confirmed = true
    view.props.profiles[1].connection_version = 'rotated'
    expect(view.state.confirmed).toBe(false)
    expect(view.state.preview).toBeNull()
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
  })
  it('提交前再次核对快照，不能沿用变化的确认', async () => {
    const view = await builder()
    const data = { ...preview, profile: { ...profile } }
    api.preview.mockResolvedValueOnce(data)
    await view.state.showPreview()
    view.state.confirmed = true
    data.profile.connection_version = 'rotated'
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
    expect(view.state.pending).toBeNull()
    expect(view.state.error).toContain('刷新连接')
  })
  it('拉取列表带当前版本，同 ID 和密钥尾号变更版本后丢弃迟到响应', async () => {
    const view = await builder()
    let resolve
    api.refreshModels.mockReturnValueOnce(new Promise(done => { resolve = done }))
    const pending = view.state.fetchModels()
    expect(api.refreshModels).toHaveBeenCalledWith(profile.id, profile.connection_version)
    view.props.profiles[0].connection_version = 'rotated'
    resolve({ models: [{ id: 'stale' }] })
    await pending
    expect(view.state.models).not.toContain('stale')
    enableJudge(view)
    api.refreshModels.mockResolvedValueOnce({ models: [] })
    await view.state.fetchModels(true)
    expect(api.refreshModels).toHaveBeenLastCalledWith(judgeProfile.id, judgeProfile.connection_version)
    expect(view.state.judgeModels).toEqual([])
    view.props.profiles[1].connection_version = 'replaced'
    view.props.profiles[1].model_cache = null
    expect(view.state.judgeCache).toBeNull()
  })
})

describe('独立输出额度和单题重测', () => {
  it('确认固定上限使用旧结果和预览实限，不用通用预算替代', async () => {
    const props = initial()
    const id = 'ability.candy'
    props.catalog.cases.push({ ...props.catalog.cases[0], id, title: '糖果', max_output_tokens: 4096 })
    const source = { ...draft(savedConfig({ case_ids: [id], max_output_tokens: 2048 })), outputLimit: 4096 }
    const view = mount(RunBuilder, { ...props, retestDraft: source })
    await settle()
    view.state.maxOutput = 8192
    api.preview.mockResolvedValueOnce({ ...preview, case_limits: { [id]: 4096 }, estimated_input_tokens: null })
    await view.state.showPreview(); await settle()
    const dialog = text(all(view.root, 'dialog')[0])
    expect(dialog).toContain('原 4,096 → 本次 4,096 tokens')
    expect(dialog).toContain('上限未提高')
    expect(dialog).toContain('动态输入，无法可靠估算')
  })
  it('手动新建只为所选鹈鹕显式传三档，通用上限独立，移除时不残留校验码', async () => {
    const view = await builder()
    const choices = all(view.root, 'select').find(n => n.props.id === 'pelican-limit')
    expect(choices.options.map(o => o._value)).toEqual([32768, 16384, 8192])
    expect(view.state.effectiveConfig.case_output_limits).toEqual({ [pelican]: 32768 })
    await change(choices, 16384)
    view.state.maxOutput = 128
    await view.state.showPreview()
    expect(api.preview).toHaveBeenCalledWith(expect.objectContaining({ case_output_limits: { [pelican]: 16384 }, max_output_tokens: 128 }))
    view.state.caseIds = []
    expect(view.state.effectiveConfig.case_output_limits).toBeUndefined()
    expect(view.state.effectiveConfig.watermark).toBeUndefined()
    expect(view.state.canPreview).toBe(false)
  })
  it.each([undefined, 8192, 16384, 32768])('旧额度 %s 不静默提高；主动变更后新建一次关联报告', async limit => {
    const consume = vi.fn()
    const config = savedConfig({ repeats: 3, reasoning_effort: { [model]: 'high', unused: 'low' },
      judge: { profile_id: 'p2', model }, watermark: { mode: 'custom', value: 'OLD123' }, watermark_code: 'NEVER',
      case_output_limits: limit ? { [pelican]: limit } : undefined })
    const view = mount(RunBuilder, { ...initial(), retestDraft: draft(config), onDraftConsumed: consume })
    await settle()
    expect(consume).toHaveBeenCalledTimes(1)
    expect(view.state.oldLimit).toBe(limit ?? 8192)
    expect(view.state.pelicanLimit).toBe(limit ?? 8192)
    expect(view.state.watermarkValue).toBe('OLD123')
    expect(api.preview).not.toHaveBeenCalled()
    expect(api.refreshModels).not.toHaveBeenCalled()
    view.props.retestDraft = null
    view.state.pelicanLimit = 32768
    view.state.watermarkValue = 'NEW456'
    await settle()
    await view.state.showPreview()
    await settle()
    expect(view.state.pending).toEqual(savedConfig({
      source_run_id: 'original', source_result_id: 'answer', case_output_limits: { [pelican]: 32768 },
      watermark: { mode: 'custom', value: 'NEW456' }, reasoning_effort: { [model]: 'high' },
    }))
    expect(text(all(view.root, 'dialog')[0])).toContain('本次 32,768 tokens')
    expect(config.watermark.value).toBe('OLD123')
    expect(config.repeats).toBe(3)
    view.state.confirmed = true
    await view.state.start()
    expect(api.createRun).toHaveBeenCalledWith(api.preview.mock.calls[0][0], preview.revision, 'idempotency-key')
    expect(view.state.source).toBeNull()
    expect(view.state.effectiveConfig.source_result_id).toBeUndefined()
  })
  it('随机码不沿用历史值；转普通测试清除关联字段', async () => {
    const config = savedConfig({ watermark: { mode: 'random', value: 'OLD' }, watermark_code: 'PREVIOUS' })
    const view = mount(RunBuilder, { ...initial(), retestDraft: draft(config) })
    await settle()
    expect(view.state.effectiveConfig.watermark).toEqual({ mode: 'random', value: '' })
    expect(view.state.effectiveConfig.watermark_code).toBeUndefined()
    view.state.source = null
    expect(view.state.effectiveConfig.source_run_id).toBeUndefined()
    expect(view.state.effectiveConfig.source_result_id).toBeUndefined()
  })
  it('原连接缺失时保留引用，禁止偷偷换到其他连接', async () => {
    const view = mount(RunBuilder, { ...initial(), retestDraft: draft(savedConfig({ profile_id: 'missing' })) })
    await settle()
    expect(view.state.profileId).toBe('missing')
    expect(text(view.root)).toContain('测试连接已失效')
    await view.state.showPreview()
    expect(api.preview).not.toHaveBeenCalled()
    expect(api.refreshModels).not.toHaveBeenCalled()
  })
  it('校验码非法或通用上限空白时不可预览', async () => {
    const view = await builder()
    view.state.watermarkMode = 'custom'
    view.state.watermarkValue = 'x!'
    expect(view.state.canPreview).toBe(false)
    view.state.watermarkValue = 'abc'
    expect(view.state.canPreview).toBe(true)
    view.state.maxOutput = ''
    expect(view.state.canPreview).toBe(false)
  })
})

describe('预览修订和重复确认保护', () => {
  it('未经勾选不提交，连点只发一次，网络失败重试沿用同一个幂等键', async () => {
    const view = await builder()
    await view.state.showPreview()
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
    view.state.confirmed = true
    api.createRun.mockRejectedValueOnce(new Error('网络断开'))
    await Promise.all([view.state.start(), view.state.start()])
    expect(api.createRun).toHaveBeenCalledTimes(1)
    expect(view.state.error).toContain('网络断开')
    await view.state.start()
    expect(api.createRun).toHaveBeenCalledTimes(2)
    expect(newRequestId).toHaveBeenCalledTimes(1)
    expect(api.createRun.mock.calls[1]).toEqual(api.createRun.mock.calls[0])
    expect(view.state.preview).toBeNull()
  })
  it('409 清空确认并要求重新预览；过期确认不能直接再次提交', async () => {
    const view = await builder()
    api.createRun.mockRejectedValueOnce(Object.assign(new Error('连接版本变化'), { status: 409 }))
    await view.state.showPreview()
    view.state.confirmed = true
    await view.state.start()
    expect(view.state.pending).toBeNull()
    expect(view.state.confirmed).toBe(false)
    expect(view.state.error).toContain('重新预览')
    await view.state.start()
    expect(api.createRun).toHaveBeenCalledTimes(1)
    api.preview.mockResolvedValueOnce({ ...preview, revision: 'updated' })
    newRequestId.mockReturnValueOnce('fresh')
    await view.state.showPreview()
    view.state.confirmed = true
    await view.state.start()
    expect(api.createRun.mock.calls[1].slice(1)).toEqual(['updated', 'fresh'])
  })
  it.each([{ revision: undefined }, { worst_requests: 241 }])('不放行无修订号或超量预览 %o', async change => {
    const view = await builder()
    api.preview.mockResolvedValueOnce({ ...preview, ...change })
    await view.state.showPreview()
    expect(view.state.error).toBeTruthy()
    expect(view.state.preview).toBeNull()
    view.state.confirmed = true
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
  })
  it('未设上限的探测明确标记未知，不把基础输出当作总上限', async () => {
    const view = await builder()
    api.preview.mockResolvedValueOnce({ ...preview, worst_output_tokens: null, worst_requests: 240 })
    await view.state.showPreview()
    await settle()
    const message = text(all(view.root, 'dialog')[0])
    expect(message).toContain('未知')
    expect(message).toContain('240 次')
    expect(message).toContain('32,768 tokens')
    expect(message).not.toContain('输出合计上限（按基础请求）')
  })
  it('页面隐藏关闭原生确认弹窗，不丢草稿', async () => {
    const view = await builder()
    await view.state.showPreview()
    await settle()
    view.state.confirmed = true
    const dialog = all(view.root, 'dialog')[0]
    expect(dialog.open).toBe(true)
    view.props.active = false
    await settle()
    expect(dialog.open).toBe(false)
    expect(all(view.root, 'dialog')).toHaveLength(0)
    expect(view.state.pending).toBeNull()
    expect(view.state.confirmed).toBe(false)
    expect(view.state.selectedModels).toEqual([model])
    expect(view.state.caseIds).toEqual([pelican])
  })
})

describe('连接、档位和引用修复', () => {
  it('重测锁定原档位，转普通测试后才能改', async () => {
    const view = mount(RunBuilder, { ...initial(), retestDraft: draft(savedConfig({ reasoning_effort: { [model]: 'high' } })) })
    await settle()
    expect(picker(view).props.disabled).toBe(true)
    await change(picker(view), 'low')
    expect(view.state.effectiveConfig.reasoning_effort[model]).toBe('high')
    view.state.source = null
    await settle()
    await change(picker(view), 'low')
    expect(view.state.effectiveConfig.reasoning_effort[model]).toBe('low')
  })
  it('按原始型号绑定档位，特殊属性名不会更改对象原型', async () => {
    const view = await builder()
    view.state.selectedModels = ['__proto__']
    await settle()
    await change(picker(view, '__proto__'), 'high')
    expect(view.state.effectiveConfig.reasoning_effort['__proto__']).toBe('high')
    expect(Object.getPrototypeOf(view.state.effectiveConfig.reasoning_effort)).toBeNull()
  })
  it('刷新失败保留旧列表，重试成功后失效模型不被静默忽略', async () => {
    const view = await builder()
    api.refreshModels.mockRejectedValueOnce(new Error('无法连接')).mockResolvedValueOnce({ models: [{ id: 'new' }, { id: 'new' }] })
    await view.state.fetchModels()
    expect(view.state.modelError).toContain('仍显示上次获取')
    expect(view.state.models).toContain(model)
    await view.state.fetchModels()
    expect(view.state.models).toEqual(['new'])
    expect(view.state.selectedModels).toEqual([model])
    expect(view.state.canPreview).toBe(false)
    expect(view.state.issues.join()).toContain(model)
  })
  it('同一连接刷新共享结果，切到别的账户不接收迟到模型', async () => {
    const view = await builder()
    view.state.judgeProfile = 'p1'
    let done
    api.refreshModels.mockReturnValueOnce(new Promise(resolve => { done = resolve }))
    const loading = view.state.fetchModels()
    await view.state.fetchModels(true)
    view.state.profileId = 'p2'
    done({ models: [{ id: 'old-connection' }] })
    await loading
    expect(api.refreshModels).toHaveBeenCalledTimes(1)
    expect(view.state.models).toEqual([model])
    expect(view.state.selectedModels).toEqual([])
    expect(view.state.judgeModels).toEqual(['old-connection'])
  })
  it('编辑等待时间时作废正在加载的预览，迟到结果不会叠出另一个弹窗', async () => {
    const view = await builder()
    let resolvePreview
    api.preview.mockReturnValueOnce(new Promise(resolve => { resolvePreview = resolve }))
    const loading = view.state.showPreview()
    view.state.openTimeout({ id: pelican, title: '鹈鹕', timeout_seconds: 1800 })
    resolvePreview(preview)
    await loading
    await settle()
    expect(view.state.preview).toBeNull()
    expect(all(view.root, 'dialog')).toHaveLength(1)
    expect(text(all(view.root, 'dialog')[0])).toContain('最长等待时间')
  })
  it('等待时长设置与输出档位互相独立，空值不提交', async () => {
    const view = await builder()
    view.state.openTimeout({ id: pelican, title: '鹈鹕', timeout_seconds: 1800 })
    view.state.timeoutMinutes = ''
    await view.state.saveTimeout()
    expect(api.setCaseTimeout).not.toHaveBeenCalled()
    view.state.timeoutMinutes = 60
    api.setCaseTimeout.mockResolvedValueOnce({ timeout_seconds: 3600, timeout_edited: true })
    await view.state.saveTimeout()
    expect(api.setCaseTimeout).toHaveBeenCalledWith(pelican, 60)
    expect(view.state.pelicanLimit).toBe(32768)
  })
})

async function submitId(view, id, judge = false) {
  await settle()
  const input = all(view.root, 'input').find(n => n.props.id === (judge ? 'manual-judge' : 'manual-model'))
  input.value = id
  for (const fn of input.listeners.input) fn({ target: input })
  await settle()
  expect(all(input.parent, 'button')[0].props.disabled).not.toBe(true)
  input.parent.props.onSubmit({ preventDefault() {} })
  await settle()
}
async function checkId(view, id, checked, judge = false) {
  await settle()
  const label = `已核对${judge ? '裁判' : ''}模型 ID：${id}`
  const input = all(view.root, 'input').find(n => n.props['aria-label'] === label)
  expect(input.props.disabled).not.toBe(true)
  input.checked = checked
  for (const fn of input.listeners.change) fn({ target: input })
  await settle()
}

describe('手动添加和核对列表外的模型 ID', () => {
  it('不支持列表时可逐项核对主模型和同连接裁判，不写缓存、方案或持久授权', async () => {
    const props = initial()
    props.profiles[0].model_cache = null
    const view = mount(RunBuilder, props)
    view.state.caseIds = [pelican]
    view.state.judgeEnabled = true
    view.state.judgeProfile = profile.id
    await settle()
    const custom = 'provider/自定义:alpha'
    await submitId(view, `  ${custom}  `)
    await submitId(view, custom, true)
    expect(view.state.selectedModels).toEqual([custom])
    expect(view.state.judgeModel).toBe(custom)
    expect(view.state.issues).toHaveLength(2)
    await checkId(view, custom, true)
    await view.state.showPreview()
    expect(api.preview).not.toHaveBeenCalled()
    expect(view.state.issues.join()).toContain('裁判模型')
    await checkId(view, custom, true, true)
    expect(view.state.canPreview).toBe(true)
    expect(all(view.root, 'button').find(n => text(n).includes('保存方案')).props.disabled).toBe(true)
    expect(view.props.profiles[0].model_cache).toBeNull()
    expect(view.state.models).toEqual([])
    expect(view.state.judgeModels).toEqual([])
    expect(api.refreshModels).not.toHaveBeenCalled()
    expect(api.savePreset).not.toHaveBeenCalled()
    api.preview.mockResolvedValueOnce({ ...preview, judge_profile: profile })
    await view.state.showPreview()
    await settle()
    expect(text(all(view.root, 'dialog')[0])).toContain('手动核对')
    const config = savedConfig({ models: [custom], judge: { profile_id: profile.id, model: custom },
      case_output_limits: { [pelican]: 32768 }, watermark: { mode: 'random', value: '' } })
    expect(api.preview).toHaveBeenCalledWith(config)
    view.state.confirmed = true
    await view.state.start()
    expect(api.createRun).toHaveBeenCalledWith(config, preview.revision, 'idempotency-key')
    expect(view.state.selectedModels).toEqual([custom])
    expect(view.state.issues).toHaveLength(2)
    expect(view.state.canPreview).toBe(false)
  })
  it('旧鹈鹕重测无缓存仍可核对原模型，但不能手填替换目标或追加裁判', async () => {
    const props = initial()
    props.profiles[0].model_cache = null
    const original = savedConfig({ reasoning_effort: { [model]: 'high' } })
    const view = mount(RunBuilder, { ...props, retestDraft: draft(original) })
    await settle()
    expect(all(view.root, 'input').some(n => ['manual-model', 'manual-judge'].includes(n.props.id))).toBe(false)
    expect(all(view.root, 'select').find(n => n.props.id === 'run-profile').props.disabled).toBe(true)
    view.state.manualModel = 'replacement'
    view.state.addManualModel()
    view.state.removeModel(model)
    expect(view.state.selectedModels).toEqual([model])
    expect(view.state.canPreview).toBe(false)
    await checkId(view, model, true)
    await view.state.showPreview()
    expect(view.state.pending).toEqual({ ...original, source_run_id: 'original', source_result_id: 'answer',
      case_output_limits: { [pelican]: 8192 }, watermark: { mode: 'random', value: '' } })
    view.state.confirmed = true
    await checkId(view, model, false)
    expect(view.state.pending).toBeNull()
    expect(view.state.confirmed).toBe(false)
    await view.state.start()
    expect(api.createRun).not.toHaveBeenCalled()
    await checkId(view, model, true)
    view.state.source = null
    expect(view.state.canPreview).toBe(false)
  })
  it('空白、控制字符、重复、超过 200 个码点或 8 个模型均不添加；边界和大小写保留', async () => {
    const view = await builder()
    enableJudge(view)
    const boundary = '🚀'.repeat(200)
    for (const id of ['   ', 'a\u0000b', 'a\u200bb', boundary + 'a', ` ${model} `]) {
      view.state.manualModel = view.state.manualJudge = id
      view.state.addManualModel()
      view.state.addManualModel(true)
      expect(view.state.manualModelIssue).toBeTruthy()
      expect(view.state.manualJudgeIssue).toBeTruthy()
    }
    expect(view.state.selectedModels).toEqual([model])
    expect(view.state.judgeModel).toBe(model)
    await submitId(view, boundary)
    await submitId(view, boundary, true)
    expect(view.state.judgeModel).toBe(boundary)
    for (const id of ['M', 'm', 'a', 'b', 'c', 'd', 'overflow']) {
      view.state.manualModel = id
      view.state.addManualModel()
    }
    expect(view.state.selectedModels).toEqual([model, boundary, 'M', 'm', 'a', 'b', 'c', 'd'])
    expect(view.state.manualModelIssue).toContain('8')
  })
  it('失效方案必须分别核对；再次套用、切换账号、版本变更和关闭裁判均不复用核对', async () => {
    const view = await builder()
    const item = preset(savedConfig({ models: ['missing'], judge: { profile_id: 'p2', model: 'missing' } }))
    view.state.loadPreset(item)
    await settle()
    await checkId(view, 'missing', true)
    await checkId(view, 'missing', true, true)
    expect(view.state.canPreview).toBe(true)
    view.state.loadPreset(item)
    expect(view.state.issues).toHaveLength(2)
    await settle()
    await checkId(view, 'missing', true)
    await checkId(view, 'missing', true, true)
    view.state.judgeEnabled = false
    view.state.judgeEnabled = true
    expect(view.state.checkedJudge).toBe(false)
    await checkId(view, 'missing', true, true)
    expect(view.state.checkedJudge).toBe(true)
    view.props.profiles[1].connection_version = 'new-judge'
    expect(view.state.checkedJudge).toBe(false)
    expect(view.state.checkedModels).toEqual(['missing'])
    view.props.profiles[0].connection_version = 'new-main'
    expect(view.state.checkedModels).toEqual([])
    expect(view.state.selectedModels).toEqual(['missing'])
    await checkId(view, 'missing', true)
    expect(view.state.checkedModels).toEqual(['missing'])
    view.state.profileId = 'p2'
    view.state.profileId = 'p1'
    await submitId(view, 'missing')
    expect(view.state.checkedModels).toEqual([])
    expect(view.state.canPreview).toBe(false)
  })
  it('服务端连接与本机不一致时撤销手动核对，保留已选 ID 和刷新入口', async () => {
    const view = await builder()
    await submitId(view, 'local-only')
    await checkId(view, 'local-only', true)
    api.preview.mockResolvedValueOnce({ ...preview, profile: { ...profile, connection_version: 'changed' } })
    await view.state.showPreview()
    await settle()
    expect(view.state.selectedModels).toEqual([model, 'local-only'])
    expect(view.state.checkedModels).toEqual([])
    expect(view.state.needsRefresh).toBe(true)
    expect(view.state.canPreview).toBe(false)
    expect(view.state.pending).toBeNull()
  })
  it('撤销裁判核对即作废预览，替换裁判不能继承核对', async () => {
    const view = await builder()
    enableJudge(view)
    await settle()
    await submitId(view, 'judge-A', true)
    await checkId(view, 'judge-A', true, true)
    api.preview.mockResolvedValueOnce({ ...preview, judge_profile: judgeProfile })
    await view.state.showPreview()
    expect(view.state.pending).not.toBeNull()
    view.state.confirmed = true
    await checkId(view, 'judge-A', false, true)
    expect(view.state.pending).toBeNull()
    expect(view.state.confirmed).toBe(false)
    await checkId(view, 'judge-A', true, true)
    await submitId(view, 'judge-B', true)
    expect(view.state.checkedJudge).toBe(false)
    expect(view.state.canPreview).toBe(false)
  })
  it('移除再添加、重新上榜后再失效，都需重新核对，列表失败不抹掉选择', async () => {
    const view = await builder()
    const id = 'extra'
    await submitId(view, id)
    await checkId(view, id, true)
    expect(view.state.canPreview).toBe(true)
    view.state.removeModel(id)
    await submitId(view, id)
    expect(view.state.canPreview).toBe(false)
    api.refreshModels.mockRejectedValueOnce(new Error('不支持列表'))
    await view.state.fetchModels()
    await checkId(view, id, true)
    expect(view.state.canPreview).toBe(true)
    api.refreshModels.mockResolvedValueOnce({ models: [{ id: model }, { id }] }).mockResolvedValueOnce({ models: [{ id: model }] })
    await view.state.fetchModels()
    expect(view.state.checkedModels).toEqual([])
    expect(view.state.canPreview).toBe(true)
    await view.state.fetchModels()
    expect(view.state.selectedModels).toEqual([model, id])
    expect(view.state.canPreview).toBe(false)
  })
})

describe('本地测试方案', () => {
  function mountPresets(config = savedConfig()) {
    return mount(TestPresets, { config, profiles: initial().profiles, disabledReason: '', disabled: false })
  }
  it('仅提交白名单字段，名称去空格，不保存校验码、来源、凭据和预览信息', async () => {
    const view = mountPresets(savedConfig({
      watermark: { mode: 'custom', value: 'NOPE' }, watermark_code: 'NOPE', source_run_id: 'run', source_result_id: 'result',
      judge: { profile_id: 'p2', model, key: 'NOPE' }, reasoning_effort: { [model]: 'low', extra: 'high' },
      case_output_limits: { [pelican]: 16384, extra: 32768 }, revision: 'NOPE', answer: 'NOPE', key: 'NOPE',
    }))
    api.savePreset.mockResolvedValueOnce(preset())
    await view.state.open('save')
    view.state.name = '   日常检测  '
    await view.state.submit()
    expect(api.savePreset).toHaveBeenCalledWith('日常检测', savedConfig({
      judge: { profile_id: 'p2', model }, reasoning_effort: { [model]: 'low' }, case_output_limits: { [pelican]: 16384 },
    }))
    expect(api.preview).not.toHaveBeenCalled()
    expect(api.createRun).not.toHaveBeenCalled()
  })
  it('改名、删除均按 ID 执行，先确认再删；失败可重试', async () => {
    const view = mountPresets()
    api.presets.mockRejectedValueOnce(new Error('方案读取失败')).mockResolvedValueOnce([preset()])
    await view.state.load()
    expect(view.state.error).toContain('读取失败')
    await view.state.load()
    await view.state.open('rename', view.state.presets[0])
    view.state.name = '新方案'
    api.renamePreset.mockResolvedValueOnce({ ...preset(), name: '新方案' })
    await view.state.submit()
    expect(api.renamePreset).toHaveBeenCalledWith('one', '新方案')
    await view.state.open('delete', view.state.presets[0])
    expect(api.deletePreset).not.toHaveBeenCalled()
    await view.state.submit()
    expect(api.deletePreset).toHaveBeenCalledWith('one')
    expect(view.state.presets).toEqual([])
  })
  it('名称留空、超过 40 字或超过 20 个方案不可保存', async () => {
    const view = mountPresets()
    await view.state.open('save')
    for (const name of [' ', 'a'.repeat(41), 'a' + String.fromCodePoint(0x200b)]) { view.state.name = name; await view.state.submit() }
    view.state.name = 'cpu Cf'
    expect(view.state.invalidName).toBe(false)
    view.state.name = '有效名称'
    view.state.presets = Array.from({ length: 20 }, (_, index) => ({ ...preset(), id: String(index) }))
    await view.state.submit()
    expect(api.savePreset).not.toHaveBeenCalled()
  })
  it('套用只填表，失效模型、题目和裁判逐项提示；不从方案带入验证码或关联字段', async () => {
    const view = await builder()
    view.state.watermarkMode = 'custom'; view.state.watermarkValue = 'OLD'
    view.state.loadPreset(preset(savedConfig({
      models: ['missing-model'], case_ids: [pelican, 'missing-case'], judge: { profile_id: 'gone', model: 'missing-judge' },
      watermark: { mode: 'custom', value: 'OLD' }, source_run_id: 'original', source_result_id: 'answer',
    })))
    await settle()
    for (const missing of ['missing-model', 'missing-case', 'gone', 'missing-judge']) expect(view.state.issues.join()).toContain(missing)
    expect(view.state.effectiveConfig.watermark).toEqual({ mode: 'random', value: '' })
    expect(view.state.effectiveConfig.source_run_id).toBeUndefined()
    expect(view.state.pelicanLimit).toBe(8192)
    expect(view.state.canPreview).toBe(false)
    expect(api.refreshModels).not.toHaveBeenCalled()
    expect(api.preview).not.toHaveBeenCalled()
    expect(api.createRun).not.toHaveBeenCalled()
  })
})

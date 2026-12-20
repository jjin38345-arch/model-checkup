// @ts-nocheck
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, reactive } from 'vue'
import RunBuilder from './components/RunBuilder.vue'
import ResultItem from './components/ResultItem.vue'
import { api } from './api'
import * as Vue from 'vue'
import { readFileSync } from 'node:fs'
import { parse, compileScript } from '@vue/compiler-sfc'
import { compile } from '@vue/compiler-dom'
import EffortSelect from './components/EffortSelect.vue'
import ModalDialog from './components/ModalDialog.vue'
for (const [component,name] of [[RunBuilder,'RunBuilder'],[EffortSelect,'EffortSelect'],[ModalDialog,'ModalDialog']]) {
 const {descriptor}=parse(readFileSync(new URL('./components/'+name+'.vue',import.meta.url),'utf8'))
 const bindings=compileScript(descriptor,{id:name}).bindings
 const {code}=compile(descriptor.template.content,{mode:'function',prefixIdentifiers:true,bindingMetadata:bindings})
 component.render=new Function('Vue',code)(Vue)
}
vi.mock('./api', () => ({ api: { effortLevels: vi.fn(), preview: vi.fn(), createRun: vi.fn(), review: vi.fn() } }))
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
const preview={requests:1,max_output_tokens:2048,estimated_input_tokens:20,warnings:[]}
function initial(protocol='chat') {return {loading:false,profiles:[{id:'p1',name:'one',protocol,base_url:'https://example.com',masked:'mock',model_cache:{models:[model,'unknown','__proto__'],fetched_at:'2026-12-18T01:00:00Z'}},{id:'p2',name:'two',protocol:'messages',base_url:'https://example.com',masked:'mock',model_cache:{models:[model],fetched_at:'2026-12-18T01:00:00Z'}}],catalog:{version:'mock',modules:[{id:'svg',name:'作品'}],cases:[{id:'svg.pelican',title:'鹈鹕',module:'svg',manual:true,estimated_input_tokens:1,max_output_tokens:2048}]}}}
async function builder(protocol='chat'){const view=mount(RunBuilder,initial(protocol));await settle();view.state.selectedModels=[model];view.state.caseIds=['svg.pelican'];await settle();return view}
function picker(view,name=model){return all(view.root,'select').find(n=>n.props['aria-label']===name+' 的推理档位')}
beforeEach(()=>{vi.resetAllMocks();const Doc=class {};const doc=new Doc();doc.activeElement=null;vi.stubGlobal('Document',Doc);vi.stubGlobal('ShadowRoot',class{});vi.stubGlobal('document',doc);vi.stubGlobal('window',{location:{origin:'http://mock.local'},addEventListener:vi.fn(),removeEventListener:vi.fn()});api.effortLevels.mockResolvedValue(table);api.preview.mockResolvedValue(preview);api.createRun.mockResolvedValue({id:'made'})})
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
    ['repeats', 2], ['maxOutput', 4096], ['concurrency', 2], ['contextSize', 8192],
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

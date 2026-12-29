// @ts-nocheck
import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { createRenderer, h, nextTick, ssrContextKey } from 'vue'
import { MOTION_OPTIONS, MOTION_STORAGE_KEY, applyMotionAttribute, normalizeMotion, readMotion, saveMotion } from './motion'
import SettingsView from './components/SettingsView.vue'
import { api } from './api'

vi.mock('./api', () => ({ api: { settings: vi.fn(), runtime: vi.fn(), packs: vi.fn(), openDataDir: vi.fn(), backupUrl: () => '/api/backup', changePassword: vi.fn(), changePort: vi.fn(), quit: vi.fn(), deletePack: vi.fn() } }))
SettingsView.render = () => null

class Host {
  constructor(tag: string, text = '') { this.tag = tag; this.text = text; this.children = []; this.parent = null; this.props = {} }
  addEventListener() {}
  removeEventListener() {}
  getRootNode() { return document }
}
function insert(child, parent, anchor) { if (child.parent) remove(child); child.parent = parent; const i = anchor ? parent.children.indexOf(anchor) : -1; parent.children.splice(i < 0 ? parent.children.length : i, 0, child) }
function remove(node) { const siblings = node.parent?.children; if (siblings) { const i = siblings.indexOf(node); if (i >= 0) siblings.splice(i, 1) } node.parent = null }
const renderer = createRenderer({ insert, remove, createElement: tag => new Host(tag), createText: text => new Host('#text', text), createComment: text => new Host('#comment', text), setText: (node, text) => { node.text = text }, setElementText: (node, text) => { node.children = []; node.text = text }, parentNode: node => node.parent, nextSibling: node => node.parent?.children[node.parent.children.indexOf(node) + 1] ?? null, patchProp: (node, key, old, value) => { node.props[key] = value }, querySelector: () => null, setScopeId: () => {}, insertStaticContent: () => { throw new Error('not used') } })
const mounted = []
function mount(props = {}) {
  const root = new Host('root')
  const app = renderer.createApp({ render: () => h(SettingsView, { accent: 'warm', ...props }) })
  app.provide(ssrContextKey, { modules: new Set() })
  app.mount(root); mounted.push(app)
  return { app, state: app._instance.subTree.component.setupState }
}
async function settle() { for (let i = 0; i < 4; i++) { await new Promise(r => setTimeout(r, 0)); await nextTick() } }

describe('界面动效偏好与开关', () => {
  beforeEach(() => {
    api.settings.mockResolvedValue({ font_size: 16, update_proxy_mode: 'system', update_proxy_url: '', fingerprint_engine: 'dubias', tokenizer_probe: false })
    api.runtime.mockResolvedValue({ mode: 'docker', port: 8789, can_change_port: false, can_quit: false, can_open_data_dir: false, port_help: '', data_dir: '/app/data' })
    api.packs.mockResolvedValue([])
  })
  afterEach(() => { for (const app of mounted.splice(0)) app.unmount(); vi.unstubAllGlobals() })

  it('默认跟随系统，非法值与存储异常回退 system，读写不抛错', () => {
    expect(normalizeMotion('on')).toBe('on')
    expect(normalizeMotion('off')).toBe('off')
    expect(normalizeMotion('system')).toBe('system')
    expect(normalizeMotion('crazy')).toBe('system')
    expect(normalizeMotion(null)).toBe('system')
    expect(MOTION_OPTIONS.map(o => o.value)).toEqual(['system', 'on', 'off'])
    expect(readMotion(null)).toBe('system')
    expect(readMotion({ getItem: () => { throw new Error('blocked') } })).toBe('system')
    expect(readMotion({ getItem: k => (k === MOTION_STORAGE_KEY ? 'off' : null) })).toBe('off')
    const saved: string[] = []
    expect(saveMotion({ setItem: (_k, v) => saved.push(v) }, 'on')).toBe(true)
    expect(saved).toEqual(['on'])
    expect(saveMotion({ setItem: () => { throw new Error('full') } }, 'off')).toBe(false)
    const root = { dataset: {} as Record<string, string> }
    applyMotionAttribute(root, 'on')
    expect(root.dataset.motion).toBe('on')
  })

  it('boot-theme.js 恢复 model-checkup-motion 且不写回 localStorage、不联网', () => {
    const script = readFileSync(new URL('../public/boot-theme.js', import.meta.url), 'utf8')
    expect(script).toContain(MOTION_STORAGE_KEY)
    expect(script).toContain('root.dataset.motion')
    expect(script).toContain("'system'")
    expect(script).not.toMatch(/fetch\(|XMLHttpRequest|setItem|removeItem/)
  })

  it('设置页动态特效三档切换立即发出 motionChanged', async () => {
    const emitted: string[] = []
    const root = new Host('root')
    const app = renderer.createApp({ render: () => h(SettingsView, { accent: 'warm', motion: 'system', onMotionChanged: (v: string) => emitted.push(v) }) })
    app.provide(ssrContextKey, { modules: new Set() })
    app.mount(root); mounted.push(app)
    const state = app._instance.subTree.component.setupState
    await settle()
    expect(state.motionValue).toBe('system')
    state.changeMotion('on'); state.changeMotion('off'); state.changeMotion('system')
    expect(emitted).toEqual(['on', 'off', 'system'])
  })

  it('主按钮悬停只过渡底色，不在过渡首帧移除渐变', () => {
    const css = readFileSync(new URL('./styles/base.css', import.meta.url), 'utf8')
    const normal = css.split('.button.primary {')[1].split('}')[0]
    const hover = css.split('.button.primary:hover:not(:disabled) {')[1].split('}')[0]
    expect(normal).toContain('background-color: var(--primary)')
    expect(normal).toContain('background-image: linear-gradient(')
    expect(hover).toContain('background-color: var(--primary-hover)')
    expect(hover).not.toMatch(/background(?:-image)?\s*:/)
  })

  it('CSS 动效开关规则：on 档排除系统 reduced-motion 限制，off 档显式关闭', () => {
    const css = [
      readFileSync(new URL('./style.css', import.meta.url), 'utf8'),
      readFileSync(new URL('./styles/base.css', import.meta.url), 'utf8'),
      readFileSync(new URL('./styles/shell.css', import.meta.url), 'utf8'),
    ].join('\n')
    expect(css).toContain(':root[data-motion="off"]')
    expect(css).toContain(':root:not([data-motion="on"])')
    expect(css).toContain('@keyframes status-breathe')
    expect(css).toContain('.status-dot-live { animation: status-breathe')
    // .nav-item 的 transition 必须包含 transform
    const navRule = css.split('\n').find(l => l.startsWith('.nav-item {') && l.includes('transition:')) || ''
    expect(navRule).toContain('transform')
    // 旧的未加门控的全局 reduced-motion 规则不得残留
    expect(css).not.toContain('@media (prefers-reduced-motion: reduce) { *, *::before')
    // 所有 reduced-motion 媒体块内每条规则的选择器都必须带 :root:not([data-motion="on"]) 门控
    const rmBlocks = [...css.matchAll(/@media \(prefers-reduced-motion: reduce\) \{([\s\S]*?)\n\}/g)]
    expect(rmBlocks.length).toBeGreaterThan(0)
    for (const block of rmBlocks) {
      const rules = block[1].split('}').map(r => r.trim()).filter(Boolean)
      for (const rule of rules) {
        const sel = rule.split('{')[0].trim()
        expect(sel.startsWith(':root:not([data-motion="on"])')).toBe(true)
      }
    }
    // 关闭态零延迟，避免卡片先空白等待再瞬现
    expect(css).toContain('animation-delay: 0s !important')
    // 文本输入框样式不能误伤 radio
    expect(css).toContain('input:not([type="checkbox"]):not([type="radio"]):not([type="file"])')
    expect(css).toContain('input[type="radio"]:not(:where(.visually-hidden))')
    expect(css).toContain(':not(:where(.visually-hidden, .switch))')
    const sv = readFileSync(new URL('./components/SettingsView.vue', import.meta.url), 'utf8')
    expect(sv).toContain('role="radiogroup"')
    expect(sv).toContain('type="radio"')
    const dash = readFileSync(new URL('./components/DashboardView.vue', import.meta.url), 'utf8')
    expect(dash).toContain('rotate(-14deg) scale(1.14)')
    expect(dash).toContain('animation: hero-sheen')
    expect(dash).not.toContain('TransitionGroup')
    expect(css).toContain('.nav-tabs::before')
    expect(css).toContain('animation: none !important')
    expect(css).toContain('dialog::backdrop')
    expect(css).not.toContain('nav-tabs::before { transform: none')
    const dial = readFileSync(new URL('./components/ui/PulseDial.vue', import.meta.url), 'utf8')
    expect(dial).toContain('animation: heartbeat')
    expect(dial).toContain('animation: orbit')
  })
})

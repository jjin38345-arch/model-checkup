// @ts-nocheck
import { readFileSync } from 'node:fs'
import { describe, expect, it, vi } from 'vitest'
import { ACCENTS, ACCENT_STORAGE_KEY, DEFAULT_ACCENT, THEME_STORAGE_KEY, applyThemeAttributes, isThemeAccent, normalizeAccent, readAccent, resolveThemeMode, saveAccent, themeColor } from './theme'

describe('首屏主题脚本与运行时定义一致', () => {
  it('首屏只恢复支持的字号，比例与应用设置保持一致', () => {
    const script = readFileSync(new URL('../public/boot-theme.js', import.meta.url), 'utf8')
    const restore = Function('document', 'window', script)
    for (const size of ['14', '16', '18', '20', '100', 'oops', null]) {
      const setProperty = vi.fn()
      const storage = { getItem: key => key === 'model-checkup-font-size' ? size : null }
      restore({ documentElement: { dataset: {}, style: { setProperty } }, querySelector: () => null },
        { localStorage: storage, matchMedia: () => ({ matches: false }) })
      if ([14, 16, 18, 20].includes(Number(size))) expect(setProperty).toHaveBeenCalledWith('--font-scale', String(Number(size) / 14))
      else expect(setProperty).not.toHaveBeenCalled()
    }
  })
  it('boot-theme.js 的浅深两套色值与 THEME_COLORS 完全相同', () => {
    const script = readFileSync(new URL('../public/boot-theme.js', import.meta.url), 'utf8')
    const match = script.match(/var colors = (\{[^;]+\});/)
    expect(match).toBeTruthy()
    const colors = Function('return ' + match![1])() as Record<string, [string, string]>
    for (const option of ACCENTS) {
      expect(colors[option.id]).toEqual([themeColor('light', option.id), themeColor('dark', option.id)])
    }
    expect(Object.keys(colors).sort()).toEqual(ACCENTS.map(option => option.id).sort())
  })
  it('boot-theme.js 只读取主题键并写入 DOM 属性，不联网、不写其他存储', () => {
    const script = readFileSync(new URL('../public/boot-theme.js', import.meta.url), 'utf8')
    expect(script).not.toMatch(/fetch\(|XMLHttpRequest|WebSocket|eval\(|innerHTML/)
    expect(script).not.toMatch(/setItem|removeItem/)
    expect(script).not.toMatch(/key|answer|password|token/i)
    expect(script).toContain(THEME_STORAGE_KEY)
    expect(script).toContain(ACCENT_STORAGE_KEY)
  })
})

describe('主题模式与配色', () => {
  it('五套配色明暗两档的按钮、提示和状态正文均保有 4.5:1 对比度', () => {
    const css = readFileSync(new URL('./styles/base.css', import.meta.url), 'utf8')
    const palettes = css.split('}').filter(rule => rule.includes('--primary:'))
    expect(palettes).toHaveLength(ACCENTS.length * 2)
    function luminance(hex: string) {
      const channels = [1, 3, 5].map(index => parseInt(hex.slice(index, index + 2), 16) / 255)
      const [r, g, b] = channels.map(c => c <= .04045 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4)
      return .2126 * r + .7152 * g + .0722 * b
    }
    for (const rule of palettes) {
      const tokens = Object.fromEntries([...rule.matchAll(/--([a-z-]+): *(#[a-f0-9]{6})/gi)].map(m => [m[1], m[2]]))
      const pairs = [
        ['on-primary', 'primary'], ['on-primary', 'primary-hover'], ['muted', 'surface'], ['muted', 'canvas'],
        ['muted', 'primary-soft'], ['primary-text', 'selected'], ['warning', 'warning-soft'],
        ['success', 'success-soft'], ['danger', 'danger-soft'],
      ]
      for (const [foreground, background] of pairs) {
        const a = luminance(tokens[foreground]); const b = luminance(tokens[background])
        expect((Math.max(a, b) + .05) / (Math.min(a, b) + .05)).toBeGreaterThanOrEqual(4.5)
      }
    }
  })
  it('默认使用暖色，并保留原有明暗模式规则', () => {
    expect(DEFAULT_ACCENT).toBe('warm')
    expect(readAccent(null)).toBe('warm')
    expect(resolveThemeMode('dark', false)).toBe('dark')
    expect(resolveThemeMode('light', true)).toBe('light')
    expect(resolveThemeMode(null, true)).toBe('dark')
    expect(resolveThemeMode('invalid', false)).toBe('light')
  })
  it('提供五套可区分的配色，非法或过期的存储值回退默认暖色', () => {
    expect(ACCENTS.map(option => option.id)).toEqual(['warm', 'ocean', 'forest', 'violet', 'amber'])
    expect(new Set(ACCENTS.map(option => option.name)).size).toBe(5)
    for (const option of ACCENTS) {
      expect(isThemeAccent(option.id)).toBe(true)
      expect(Object.values(option.preview).every(value => /^#[0-9a-f]{6}$/i.test(value))).toBe(true)
    }
    expect(normalizeAccent('__proto__')).toBe('warm')
    expect(normalizeAccent('')).toBe('warm')
    expect(normalizeAccent(null)).toBe('warm')
    expect(readAccent({ getItem: key => key === ACCENT_STORAGE_KEY ? 'forest' : null })).toBe('forest')
    expect(readAccent({ getItem: () => 'not-a-theme' })).toBe('warm')
  })
  it('存储不可用时不抛错，不破坏当前主题', () => {
    const failing = { getItem: () => { throw new Error('blocked') }, setItem: () => { throw new Error('blocked') } }
    expect(readAccent(failing)).toBe('warm')
    expect(saveAccent(failing, 'ocean')).toBe(false)
    const setItem = vi.fn()
    expect(saveAccent({ setItem }, 'violet')).toBe(true)
    expect(setItem).toHaveBeenCalledWith(ACCENT_STORAGE_KEY, 'violet')
  })
  it('配色和明暗同时写入 DOM 与浏览器栏颜色', () => {
    const root = { dataset: {} as Record<string, string> }
    const meta = { setAttribute: vi.fn() }
    applyThemeAttributes(root, meta, 'dark', 'ocean')
    expect(root.dataset).toEqual({ theme: 'dark', accent: 'ocean' })
    expect(meta.setAttribute).toHaveBeenLastCalledWith('content', '#121b21')
    applyThemeAttributes(root, meta, 'light', 'violet')
    expect(root.dataset).toEqual({ theme: 'light', accent: 'violet' })
    expect(meta.setAttribute).toHaveBeenLastCalledWith('content', '#6d50a8')
    for (const mode of ['light', 'dark'] as const) for (const option of ACCENTS) expect(themeColor(mode, option.id)).toMatch(/^#[0-9a-f]{6}$/)
    expect(themeColor('invalid' as never, 'ocean')).toBe(themeColor('light', 'ocean'))
    applyThemeAttributes(root, meta, 'invalid' as never, '__proto__' as never)
    expect(root.dataset).toEqual({ theme: 'light', accent: 'warm' })
  })
})

describe('主题存储键兼容', () => {
  it('配色与明暗使用独立键，原有明暗偏好不被覆盖', () => {
    const values = new Map([[THEME_STORAGE_KEY, 'dark']])
    const storage = { getItem: (key: string) => values.get(key) ?? null, setItem: (key: string, value: string) => values.set(key, value) }
    expect(readAccent(storage)).toBe('warm')
    saveAccent(storage, 'amber')
    expect(values.get(THEME_STORAGE_KEY)).toBe('dark')
    expect(values.get(ACCENT_STORAGE_KEY)).toBe('amber')
    expect(readAccent(storage)).toBe('amber')
  })
})

describe('路由切换后的主内容焦点', () => {
  it('锁定后丢弃报告草稿、来源及历史恢复位置，单题重测传递到表单后即消费', () => {
    const source = readFileSync(new URL('./App.vue', import.meta.url), 'utf8')
    const expire = source.slice(source.indexOf('function expire()'), source.indexOf('function onExpired()'))
    for (const op of ['clearSession()', 'stopService()', 'clearHistoryState()', 'retestDraft.value = null', "scheduleSourceRunId.value = ''", "runId.value = ''"]) {
      expect(expire).toContain(op)
    }
    expect(source).toContain('@retest="retest"')
    expect(source).toContain('@draft-consumed="retestDraft = null"')
    expect(source).toContain(':active="page === \'start\'"')
  })
  it('路由切换时焦点进入主内容并回到页首，不使用会把标题顶到吸顶栏下面的 scrollIntoView', () => {
    const source = readFileSync(new URL('./App.vue', import.meta.url), 'utf8')
    const start = source.indexOf('async function focusRouteMain()')
    const end = source.indexOf('// 「跳转到主内容」')
    expect(start).toBeGreaterThan(-1)
    expect(end).toBeGreaterThan(start)
    const code = source.slice(start, end).replace(/\/\/.*$/gm, '')
    expect(code).toContain('focus({ preventScroll: true })')
    expect(code).toContain('window.scrollTo({ top: 0 })')
    expect(code).not.toContain('scrollIntoView')
    expect(source.slice(source.indexOf('function routeChanged()'), source.indexOf('function navigate('))).toContain('focusRouteMain()')
  })
  it('「跳转到主内容」快捷链接只聚焦主内容，不会把页面滚回页首', () => {
    const source = readFileSync(new URL('./App.vue', import.meta.url), 'utf8')
    const start = source.indexOf('async function focusMain()')
    const end = source.indexOf('function routeChanged()')
    expect(start).toBeGreaterThan(-1)
    const code = source.slice(start, end).replace(/\/\/.*$/gm, '')
    expect(code).toContain("getElementById('main-content')?.focus()")
    expect(code).not.toContain('window.scrollTo')
    expect(source).toContain('@click.prevent="focusMain"')
  })
})

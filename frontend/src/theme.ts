export type ThemeMode = 'light' | 'dark'
export type ThemeAccent = 'warm' | 'ocean' | 'forest' | 'violet' | 'amber'

export interface AccentPreview { background: string; surface: string; accent: string; strong: string; muted: string }

export interface AccentOption {
  id: ThemeAccent
  name: string
  description: string
  preview: AccentPreview
}

export const THEME_STORAGE_KEY = 'model-checkup-theme'
export const ACCENT_STORAGE_KEY = 'model-checkup-accent'
export const DEFAULT_ACCENT: ThemeAccent = 'warm'

export const ACCENTS: AccentOption[] = [
  { id: 'warm', name: '暖樱', description: '现在的配色，温暖克制', preview: { background: '#f4ecea', surface: '#fffaf9', accent: '#c8474d', strong: '#9c343b', muted: '#735f5c' } },
  { id: 'ocean', name: '海盐', description: '清爽冷静的蓝绿配色', preview: { background: '#edf3f6', surface: '#fafdff', accent: '#1f6e9e', strong: '#175c84', muted: '#506875' } },
  { id: 'forest', name: '松林', description: '沉静的绿色，适合长时间使用', preview: { background: '#eef3ee', surface: '#fafdf9', accent: '#2f7259', strong: '#225e48', muted: '#50695b' } },
  { id: 'violet', name: '暮紫', description: '柔和的紫罗兰色调', preview: { background: '#f2eff7', surface: '#fcfaff', accent: '#6d50a8', strong: '#5b4292', muted: '#6c6080' } },
  { id: 'amber', name: '琥珀', description: '明亮的金棕色点缀', preview: { background: '#f5f0e8', surface: '#fffdf8', accent: '#956013', strong: '#7a4f0d', muted: '#715f48' } },
]

export const THEME_COLORS: Record<ThemeMode, Record<ThemeAccent, string>> = {
  light: { warm: '#b9363d', ocean: '#1f6e9e', forest: '#2f7259', violet: '#6d50a8', amber: '#956013' },
  dark: { warm: '#171413', ocean: '#121b21', forest: '#121a16', violet: '#18141f', amber: '#191610' },
}

export function isThemeMode(value: unknown): value is ThemeMode { return value === 'light' || value === 'dark' }
export function isThemeAccent(value: unknown): value is ThemeAccent { return ACCENTS.some(option => option.id === value) }

export function normalizeAccent(value: unknown): ThemeAccent { return isThemeAccent(value) ? value : DEFAULT_ACCENT }
export function resolveThemeMode(saved: unknown, prefersDark: boolean): ThemeMode {
  if (isThemeMode(saved)) return saved
  return prefersDark ? 'dark' : 'light'
}
export function normalizeThemeMode(value: unknown): ThemeMode { return isThemeMode(value) ? value : 'light' }
export function themeColor(mode: ThemeMode, accent: ThemeAccent): string { return THEME_COLORS[normalizeThemeMode(mode)][normalizeAccent(accent)] }

export interface ThemeStorage { getItem(key: string): string | null; setItem(key: string, value: string): void }
export function readAccent(storage: Pick<ThemeStorage, 'getItem'> | null | undefined): ThemeAccent {
  try { return normalizeAccent(storage?.getItem(ACCENT_STORAGE_KEY)) } catch { return DEFAULT_ACCENT }
}
export function saveAccent(storage: Pick<ThemeStorage, 'setItem'> | null | undefined, accent: ThemeAccent): boolean {
  try { storage?.setItem(ACCENT_STORAGE_KEY, accent); return true } catch { return false }
}

export function applyThemeAttributes(root: Pick<HTMLElement, 'dataset'> | null | undefined, meta: Pick<Element, 'setAttribute'> | null | undefined, mode: ThemeMode, accent: ThemeAccent): void {
  const safeMode = normalizeThemeMode(mode)
  const safeAccent = normalizeAccent(accent)
  if (root) { root.dataset.theme = safeMode; root.dataset.accent = safeAccent }
  meta?.setAttribute('content', themeColor(safeMode, safeAccent))
}

/** 界面动效偏好：纯浏览器本地展示偏好，兼容系统「减少动态效果」并可手动覆盖。 */
export type MotionPreference = 'system' | 'on' | 'off'

export const MOTION_STORAGE_KEY = 'model-checkup-motion'
export const DEFAULT_MOTION: MotionPreference = 'system'
export const MOTION_OPTIONS: { value: MotionPreference; label: string; description: string }[] = [
  { value: 'system', label: '跟随系统', description: '系统开启「减少动态效果」时自动关闭动画（默认）' },
  { value: 'on', label: '开启动态特效', description: '即使系统限制了动画，也在本页面显示卡片与图标动效' },
  { value: 'off', label: '减少动态效果', description: '关闭旋转、漂浮与光效，界面更安静' },
]

export function isMotionPreference(value: unknown): value is MotionPreference {
  return value === 'system' || value === 'on' || value === 'off'
}

export function normalizeMotion(value: unknown): MotionPreference {
  return isMotionPreference(value) ? value : DEFAULT_MOTION
}

export interface MotionStorage { getItem(key: string): string | null; setItem(key: string, value: string): void }

export function readMotion(storage: Pick<MotionStorage, 'getItem'> | null | undefined): MotionPreference {
  try { return normalizeMotion(storage?.getItem(MOTION_STORAGE_KEY)) } catch { return DEFAULT_MOTION }
}

export function saveMotion(storage: Pick<MotionStorage, 'setItem'> | null | undefined, motion: MotionPreference): boolean {
  try { storage?.setItem(MOTION_STORAGE_KEY, normalizeMotion(motion)); return true } catch { return false }
}

export function applyMotionAttribute(root: Pick<HTMLElement, 'dataset'> | null | undefined, motion: MotionPreference): void {
  if (root) root.dataset.motion = normalizeMotion(motion)
}

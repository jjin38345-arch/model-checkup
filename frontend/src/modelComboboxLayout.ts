// 模型候选浮层的纯定位计算。浏览器回归覆盖真实布局，这里为边界数值提供快速单测。
export interface ComboRect { left: number; width: number; top: number; bottom: number }
export interface ComboLayout { placement: 'down' | 'up'; maxHeight: number; left: number; width: number; top: number | null; bottom: number | null; maxWidth: number }
export const COMBO_MAX_HEIGHT = 288
export const COMBO_GAP = 4
// 一项的字体行高在界面最大字号（20）下约 24px，加行内边距 16px、列表边框与内边距约 10px，总计约 50px。
// 低于 52px 不能保证完整显示一项，组件收起列表，不留下被裁剪的空壳。
export const COMBO_MIN_HEIGHT = 52
export const COMBO_VIEWPORT_PADDING = 8

/** 与组件共用同一规则：下方不足 220px 且上方更宽时向上翻转；maxHeight 是有 no-space 下限供组件判断；两侧均不超出视口。 */
export function placeCombobox(box: ComboRect, viewportWidth: number, viewportHeight: number, minWidth = 0): ComboLayout {
  const gap = COMBO_VIEWPORT_PADDING
  const below = viewportHeight - box.bottom - gap
  const above = box.top - gap
  const placement = below < 220 && above > below ? 'up' : 'down'
  const available = placement === 'down' ? below : above
  const maxHeight = Math.max(0, Math.min(COMBO_MAX_HEIGHT, available - COMBO_GAP))
  const maxWidth = Math.max(0, viewportWidth - 2 * gap)
  const width = Math.min(Math.max(0, box.width, minWidth), maxWidth)
  const left = Math.max(gap, Math.min(box.left, viewportWidth - width - gap))
  return {
    placement, maxHeight, left, width, maxWidth,
    top: placement === 'down' ? box.bottom + COMBO_GAP : null,
    bottom: placement === 'up' ? viewportHeight - box.top + COMBO_GAP : null,
  }
}

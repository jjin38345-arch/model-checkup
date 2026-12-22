// @ts-nocheck
import { describe, expect, it } from 'vitest'
import { COMBO_GAP, COMBO_MAX_HEIGHT, placeCombobox } from './modelComboboxLayout'

describe('模型下拉浮层的视口定位', () => {
  it('空间充足时在输入框下方展开，与输入框等宽左对齐', () => {
    const result = placeCombobox({ left: 340, width: 600, top: 120, bottom: 163 }, 1280, 760)
    expect(result.placement).toBe('down')
    expect(result.top).toBe(163 + COMBO_GAP)
    expect(result.bottom).toBeNull()
    expect(result.left).toBe(340)
    expect(result.width).toBe(600)
    expect(result.maxHeight).toBe(COMBO_MAX_HEIGHT)
  })
  it('下方不足 220px 且上方更高时向上展开，底边贴近输入框', () => {
    const result = placeCombobox({ left: 340, width: 600, top: 522, bottom: 565 }, 1280, 760)
    expect(result.placement).toBe('up')
    expect(result.top).toBeNull()
    expect(result.bottom).toBe(760 - 522 + COMBO_GAP)
    expect(result.maxHeight).toBe(COMBO_MAX_HEIGHT)
    // 顶边 = 视口高 - CSS bottom - maxHeight，始终留出 8px 内边距。
    expect(760 - result.bottom - result.maxHeight).toBeGreaterThanOrEqual(8)
  })
  it('下方已低于视口时优先向上，不会把列表推到屏幕下方', () => {
    for (const height of [300, 350, 480, 620]) {
      const result = placeCombobox({ left: 20, width: 340, top: height - 100, bottom: height - 55 }, 390, height)
      expect(result.placement).toBe('up')
      expect(result.bottom).toBe(height - (height - 100) + COMBO_GAP)
      expect(height - result.bottom - result.maxHeight).toBeGreaterThanOrEqual(8)
      expect(result.maxHeight).toBeLessThanOrEqual(COMBO_MAX_HEIGHT)
    }
  })
  it('输入框位于视口外时不生成负高度或视口外坐标', () => {
    const topEdge = placeCombobox({ left: 340, width: 600, top: -60, bottom: -18 }, 1280, 760)
    // 输入框完全在屏幕上沿之外时组件先 hide()，这里只保证纯函数不产生负高度或 NaN。
    expect(['up', 'down']).toContain(topEdge.placement)
    expect(topEdge.maxHeight).toBeGreaterThanOrEqual(0)
    expect(Number.isFinite(topEdge.top ?? topEdge.bottom)).toBe(true)
    expect(topEdge.maxHeight).not.toBeNaN()
    const noSpace = placeCombobox({ left: 10, width: 360, top: 0, bottom: 620 }, 390, 620)
    expect(noSpace.maxHeight).toBe(0)
    expect(Number.isFinite(noSpace.top)).toBe(true)
    const belowOnly = placeCombobox({ left: 0, width: 360, top: 600, bottom: 650 }, 390, 620)
    expect(belowOnly.placement).toBe('up')
    expect(belowOnly.maxHeight).toBe(COMBO_MAX_HEIGHT)
    expect(belowOnly.bottom).toBe(24)
  })
  it('左右边缘向内钳制；候选比输入框窄时保留输入框宽度，超出视口不溢出', () => {
    expect(placeCombobox({ left: -40, width: 360, top: 100, bottom: 140 }, 390, 760).left).toBe(8)
    expect(placeCombobox({ left: 360, width: 200, top: 100, bottom: 140 }, 390, 760)).toMatchObject({ left: 182, width: 200 })
    expect(placeCombobox({ left: 40, width: 20, top: 100, bottom: 140 }, 390, 760, 280)).toMatchObject({ left: 40, width: 280 })
    expect(placeCombobox({ left: 0, width: 500, top: 100, bottom: 140 }, 390, 760)).toMatchObject({ left: 8, width: 374 })
    expect(placeCombobox({ left: 370, width: 600, top: 100, bottom: 140 }, 390, 760)).toMatchObject({ left: 8, width: 374 })
    const tiny = placeCombobox({ left: 0, width: 600, top: 100, bottom: 140 }, 4, 760)
    expect(tiny.width).toBe(0)
    expect(tiny.left).toBe(8)
  })
  it('放大字体使输入框变高时仍按实际矩形定位与限高', () => {
    const normal = placeCombobox({ left: 24, width: 330, top: 150, bottom: 193 }, 390, 620)
    // 下方不足 220 时只有上方空间更大才向上；否则仍向下并压缩最高度。
    expect(normal.placement).toBe('down')
    // 下方不足 220 且上方更宽时翻上去，最高度按上方可用空间压缩。
    const large = placeCombobox({ left: 24, width: 330, top: 140, bottom: 213 }, 390, 340)
    expect(large.placement).toBe('up')
    expect(large.top).toBeNull()
    expect(large.maxHeight).toBe(140 - 8 - 4)
    expect(340 - large.bottom - large.maxHeight).toBe(8)
    // 下方不足 220 但上方更窄时保持向下，并压缩到下方可用空间，不覆盖输入框。
    const compressed = placeCombobox({ left: 24, width: 330, top: 140, bottom: 213 }, 390, 420)
    expect(compressed.placement).toBe('down')
    expect(compressed.maxHeight).toBe(420 - 213 - 8 - 4)
    expect(compressed.top).toBe(217)
    // 上下都充裕时向上仍不超过 288px 的舒适高度。
    const staged = placeCombobox({ left: 24, width: 330, top: 310, bottom: 350 }, 390, 560)
    expect(staged.placement).toBe('up')
    expect(staged.maxHeight).toBe(COMBO_MAX_HEIGHT)
    expect(560 - staged.bottom - staged.maxHeight).toBeGreaterThanOrEqual(8)
  })
})

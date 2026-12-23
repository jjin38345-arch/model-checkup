import { describe, expect, it } from 'vitest'
import type { Schedule, SchedulePatch, ScheduleResult } from './types'
import { needsScheduleConfirmation, resultCountSummary, scheduleStatistics } from './schedule'

const plan: Schedule = {
  id: 's1', name: '测试', kind: 'probe', enabled: true, interval_minutes: 60,
  max_results: 50, next_run_at: null, last_run_at: null, last_status: null,
}

function confirmation(patch: SchedulePatch) {
  return needsScheduleConfirmation(plan, patch)
}

describe('定时计划费用确认边界', () => {
  it('新建仅启用时需要确认，暂停创建不需要', () => {
    expect(needsScheduleConfirmation(null, { name: '新计划', kind: 'probe', interval_minutes: 60, enabled: true, max_results: 50, profile_id: 'p', model: 'm' })).toBe(true)
    expect(needsScheduleConfirmation(null, { name: '新计划', kind: 'probe', interval_minutes: 60, enabled: false, max_results: 50, profile_id: 'p', model: 'm' })).toBe(false)
  })
  it('暂停计划启用、启用计划改频率都需要重新确认', () => {
    expect(confirmation({ enabled: true })).toBe(false)
    expect(needsScheduleConfirmation({ ...plan, enabled: false }, { enabled: true })).toBe(true)
    expect(confirmation({ interval_minutes: 30 })).toBe(true)
    expect(confirmation({ interval_minutes: 60 })).toBe(false)
  })
  it('改名、调整历史上限以及同时暂停和改频率不触发启用确认', () => {
    expect(confirmation({ name: '新名称' })).toBe(false)
    expect(confirmation({ max_results: 20 })).toBe(false)
    expect(confirmation({ enabled: false, interval_minutes: 30 })).toBe(false)
  })
})

describe('定时历史统计', () => {
  const entry = (status: ScheduleResult['status'], at: string, total_ms?: number): ScheduleResult => ({ status, at, total_ms })
  it('只把实际完成或失败的执行计入成功率，跳过不计入分母', () => {
    const stats = scheduleStatistics([
      entry('skipped_locked', '2026-01-04T00:00:00Z'),
      entry('failed', '2026-01-03T00:00:00Z', 300),
      entry('completed', '2026-01-02T00:00:00Z', 100),
      entry('passed', '2026-01-01T00:00:00Z', 200),
    ])
    expect(stats.successRate).toBe(67)
    expect(stats.averageMs).toBe(200)
    expect(stats.lastSuccessAt).toBe('2026-01-02T00:00:00Z')
  })
  it('空历史和全部跳过都显示空统计', () => {
    expect(scheduleStatistics([])).toEqual({ successRate: null, averageMs: null, lastSuccessAt: null })
    expect(scheduleStatistics([entry('skipped_offline', '2026-01-01T00:00:00Z')]).successRate).toBeNull()
  })
})
describe('整份重测逐题结果摘要', () => {
  it('按 result_counts 生成中文摘要，只列非零状态；旧历史没有计数时留空', () => {
    expect(resultCountSummary({ passed: 6, failed: 1, error: 1, unsupported: 1 })).toBe('通过 6 · 未通过 1 · 请求错误 1 · 不支持 1')
    expect(resultCountSummary({ passed: 2, review: 1 })).toBe('通过 2 · 待评审 1')
    expect(resultCountSummary(undefined)).toBe('')
    expect(resultCountSummary({ passed: 0, failed: 0 })).toBe('')
  })
})

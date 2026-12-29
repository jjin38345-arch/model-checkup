import { describe, expect, it } from 'vitest'
import type { Schedule, ScheduleCreate, SchedulePatch, SchedulePreview, ScheduleResult } from './types'
import { needsScheduleConfirmation, outputBudget, resultCountSummary, scheduleBudget, scheduleRequestIds, scheduleResultSummary, scheduleStatistics, validSchedulePreview } from './schedule'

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
    expect(resultCountSummary({ truncated: 2, failed: 1 })).toBe('输出截断 2 · 未通过 1')
  })
})

describe('定时复签与输出额度', () => {
  it('预览缺少修订、额度不一致、超额或频率变化时不能继续确认', () => {
    const preview: SchedulePreview = {
      kind: 'probe', config: { kind: 'probe', profile_id: 'local', model: 'mock' }, interval_minutes: 60,
      requests: 1, worst_requests: 1, worst_output_tokens: 256, warnings: [],
      confirmation: { revision: 'current', config_hash: 'settings', worst_requests: 1, interval_minutes: 60, accepted: false },
    }
    expect(validSchedulePreview(preview)).toBe(true)
    expect(validSchedulePreview({ ...preview, worst_output_tokens: null })).toBe(true)
    expect(validSchedulePreview({ ...preview, confirmation: { ...preview.confirmation, revision: null } })).toBe(false)
    expect(validSchedulePreview({ ...preview, interval_minutes: 5 })).toBe(false)
    expect(validSchedulePreview({ ...preview, worst_requests: 2 })).toBe(false)
    expect(validSchedulePreview({ ...preview, worst_requests: 241, confirmation: { ...preview.confirmation, worst_requests: 241 } })).toBe(false)
  })
  it('待重新确认不计入成功率与耗时，启用前需重新预览', () => {
    const paused: Schedule = { ...plan, kind: 'run', enabled: false, needs_confirmation: true }
    expect(needsScheduleConfirmation(paused, { enabled: true })).toBe(true)
    expect(needsScheduleConfirmation(paused, { name: '仅改名' })).toBe(false)
    expect(scheduleStatistics([{ status: 'needs_confirmation', at: '2026-01-01', total_ms: 0 }])).toEqual({ successRate: null, averageMs: null, lastSuccessAt: null })
  })
  it('明确区分固定探活、缺少快照、无总上限与零额度', () => {
    expect(scheduleBudget(plan)).toBe('固定 1 次 · 256 tokens')
    const run: Schedule = { ...plan, kind: 'run' }
    expect(scheduleBudget(run)).toBe('尚未确认')
    expect(scheduleBudget({ ...run, confirmed_worst_requests: 0, confirmed_output_tokens: 0 })).toBe('最多 0 次 · 0 tokens')
    expect(scheduleBudget({ ...run, confirmed_worst_requests: 22, confirmed_output_tokens: null })).toContain('上限未知')
    expect(outputBudget(32768)).toBe('32,768 tokens')
    expect(outputBudget(undefined)).toBe('未记录')
  })
})

describe('计划创建防重与历史显示口径', () => {
  it('初次打开生成一次；确认、超时重试、同修订再次预览共用编号，改配置或修订才换号', () => {
    let serial = 0
    const ids = scheduleRequestIds(() => `id-${++serial}`)
    expect(serial).toBe(1)
    const body: ScheduleCreate = { name: '试验', kind: 'run', source_run_id: 'run-1', enabled: true, interval_minutes: 60, max_results: 50 }
    const proof = { revision: 'r1', config_hash: 'c1', worst_requests: 2, interval_minutes: 60, accepted: false }
    expect(ids(body, proof)).toBe('id-1')
    expect(ids({ ...body, confirmation: { ...proof, accepted: true } })).toBe('id-1')
    expect(ids(body, proof)).toBe('id-1')
    expect(ids(body, { ...proof, revision: 'r2' })).toBe('id-2')
    expect(ids({ ...body, name: '新名称' }, { ...proof, revision: 'r2' })).toBe('id-3')
    expect(ids({ ...body, enabled: false })).toBe('id-4')
    expect(ids({ ...body, enabled: false })).toBe('id-4')
  })
  it('同时展示重建计数与原判；仅有旧口径时注明原判，不把截断猜成未通过', () => {
    const record: ScheduleResult = { at: '2026-01-01', status: 'completed', result_counts: { failed: 1 } }
    expect(scheduleResultSummary({ ...record, display_result_counts: { truncated: 1 } })).toBe('输出截断 1（原判：未通过 1）')
    expect(scheduleResultSummary({ ...record, legacy_counts: true })).toBe('原判：未通过 1')
    expect(scheduleResultSummary({ ...record, display_result_counts: { failed: 1 } })).toBe('未通过 1')
    expect(scheduleResultSummary({ ...record, legacy_counts: true, display_result_counts: { failed: 1 } })).toBe('未通过 1（与原判一致）')
    expect(scheduleResultSummary({ ...record, result_counts: undefined, display_result_counts: { passed: 1 } })).toBe('通过 1')
  })
})

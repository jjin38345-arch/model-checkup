import type { Schedule, ScheduleCreate, SchedulePatch, ScheduleResult } from './types'

/** 与后端一致：只有从暂停转为启用，或已启用计划改变执行间隔时需要重新确认。 */
export function needsScheduleConfirmation(schedule: Schedule | null, body: ScheduleCreate | SchedulePatch) {
  if (!schedule) return body.enabled === true
  const enabled = body.enabled ?? schedule.enabled
  const intervalChanged = body.interval_minutes !== undefined && body.interval_minutes !== schedule.interval_minutes
  return enabled && (!schedule.enabled || intervalChanged)
}

export function scheduleStatistics(history: ScheduleResult[]) {
  const finished = history.filter(item => ['passed', 'completed', 'failed'].includes(item.status))
  const succeeded = finished.filter(item => item.status === 'passed' || item.status === 'completed').length
  const durations = history.map(item => item.total_ms).filter((value): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0)
  const lastSuccess = history.find(item => item.status === 'passed' || item.status === 'completed')
  return {
    successRate: finished.length ? Math.round(succeeded / finished.length * 100) : null,
    averageMs: durations.length ? Math.round(durations.reduce((sum, value) => sum + value, 0) / durations.length) : null,
    lastSuccessAt: lastSuccess?.at || null,
  }
}
/** 整份重测完成后按逐题状态给出摘要，例如「通过 6 · 未通过 1 · 请求错误 1 · 不支持 1」。旧历史没有 result_counts 时返回空串。 */
const countLabels: Record<string, string> = { passed: '通过', failed: '未通过', error: '请求错误', unsupported: '不支持', review: '待评审', cancelled: '已取消', observed: '已观测', unknown: '其他' }
export function resultCountSummary(counts: Record<string, number> | null | undefined) {
  if (!counts) return ''
  return Object.entries(counts)
    .filter(([, count]) => typeof count === 'number' && count > 0)
    .map(([status, count]) => `${countLabels[status] || status} ${count}`)
    .join(' · ')
}

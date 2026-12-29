import type { Schedule, ScheduleCreate, SchedulePatch, SchedulePreview, ScheduleResult } from './types'
import { number } from './utils'

/** 每个新建弹窗独立持有。回执丢失后重试复用同一编号，表单或预览修订变化才换号。 */
export function scheduleRequestIds(generate: () => string) {
  let id = generate()
  let previous: string | undefined
  return (body: ScheduleCreate, proof = body.confirmation) => {
    const next = JSON.stringify([body.name, body.kind, body.interval_minutes, body.enabled, body.max_results,
      body.source_run_id, body.profile_id, body.model, proof?.revision, proof?.config_hash, proof?.worst_requests])
    if (previous !== undefined && previous !== next) id = generate()
    previous = next
    return id
  }
}

/** 与后端一致：只有从暂停转为启用，或已启用计划改变执行间隔时需要重新确认。 */
export function needsScheduleConfirmation(schedule: Schedule | null, body: ScheduleCreate | SchedulePatch) {
  if (!schedule) return body.enabled === true
  const enabled = body.enabled ?? schedule.enabled
  const intervalChanged = body.interval_minutes !== undefined && body.interval_minutes !== schedule.interval_minutes
  return enabled && (!schedule.enabled || intervalChanged)
}

/** 只允许把当前展示过的额度和频率回传；后端仍在启用时校验签名与版本。 */
export function validSchedulePreview(preview: SchedulePreview | null) {
  if (!preview?.confirmation?.revision || !preview.confirmation.config_hash) return false
  const { requests, worst_requests, worst_output_tokens, interval_minutes, confirmation } = preview
  return Number.isInteger(requests) && requests >= 0 && Number.isInteger(worst_requests)
    && requests <= worst_requests && worst_requests <= 240 && confirmation.worst_requests === worst_requests
    && Number.isInteger(interval_minutes) && interval_minutes >= 5 && interval_minutes <= 10080
    && confirmation.interval_minutes === interval_minutes
    && (worst_output_tokens === null || (typeof worst_output_tokens === 'number' && Number.isSafeInteger(worst_output_tokens) && worst_output_tokens >= 0))
}

export function scheduleStatistics(history: ScheduleResult[]) {
  const finished = history.filter(item => ['passed', 'completed', 'failed'].includes(item.status))
  const succeeded = finished.filter(item => item.status === 'passed' || item.status === 'completed').length
  const durations = finished.map(item => item.total_ms).filter((value): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0)
  const lastSuccess = history.find(item => item.status === 'passed' || item.status === 'completed')
  return {
    successRate: finished.length ? Math.round(succeeded / finished.length * 100) : null,
    averageMs: durations.length ? Math.round(durations.reduce((sum, value) => sum + value, 0) / durations.length) : null,
    lastSuccessAt: lastSuccess?.at || null,
  }
}
/** 整份重测完成后按逐题状态给出摘要，例如「通过 6 · 未通过 1 · 请求错误 1 · 不支持 1」。旧历史没有 result_counts 时返回空串。 */
const countLabels: Record<string, string> = { passed: '通过', failed: '未通过', truncated: '输出截断', error: '请求错误', unsupported: '不支持', review: '待评审', reviewed: '已评分', cancelled: '已取消', observed: '已观测', unknown: '其他' }
export function resultCountSummary(counts: Record<string, number> | null | undefined) {
  if (!counts) return ''
  return Object.entries(counts)
    .filter(([, count]) => typeof count === 'number' && count > 0)
    .map(([status, count]) => `${countLabels[status] || status} ${count}`)
    .join(' · ')
}

/** 旧执行记录保留原判；能按报告重建展示口径时，优先列出展示结果。 */
export function scheduleResultSummary(item: ScheduleResult) {
  const original = resultCountSummary(item.result_counts)
  const display = resultCountSummary(item.display_result_counts)
  const changed = item.display_result_counts && Object.keys({ ...item.result_counts, ...item.display_result_counts })
    .some(key => (item.result_counts?.[key] || 0) !== (item.display_result_counts?.[key] || 0))
  if (original && display && !changed && item.legacy_counts) return `${display}（与原判一致）`
  if (original && (item.legacy_counts || changed)) return display ? `${display}（原判：${original}）` : `原判：${original}`
  return display || original
}

/** 0 是真实的零请求；null 是包含无上限探测，undefined 才是未记录。 */
export function outputBudget(tokens?: number | null) {
  if (tokens === undefined) return '未记录'
  if (tokens === null) return '上限未知（含不限额探测）'
  return `${number(tokens)} tokens`
}

export function scheduleBudget(schedule: Schedule) {
  if (schedule.confirmed_worst_requests != null) {
    return `最多 ${number(schedule.confirmed_worst_requests)} 次 · ${outputBudget(schedule.confirmed_output_tokens)}`
  }
  return schedule.kind === 'probe' ? '固定 1 次 · 256 tokens' : '尚未确认'
}

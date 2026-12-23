import type { FingerprintResult, ResultStatus, RunStatus, TestResult } from './types'

export const runLabels: Record<RunStatus, string> = {
  queued: '排队中', running: '进行中', completed: '已完成', cancelled: '已取消', interrupted: '已中断', failed: '失败',
}
export const resultLabels: Record<ResultStatus, string> = {
  passed: '通过', failed: '未通过', error: '请求错误', unsupported: 'N/A · 不支持', review: '待评审', cancelled: '已取消', observed: '已观测',
}
export const isLive = (status: RunStatus) => status === 'queued' || status === 'running'
export const number = (value: number | null | undefined, digits = 0) =>
  value == null || !Number.isFinite(value) ? '—' : value.toLocaleString('zh-CN', { maximumFractionDigits: digits })
export function dateTime(value: string) {
  const date = new Date(value)
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
}
export function maskedCredential(value: string) {
  const text = String(value || '')
  if (!text) return '••••'
  if (/\*{3,}|•{3,}|…/.test(text)) return text.slice(0, 64)
  return text.length <= 4 ? '••••' : `•••• ${text.slice(-4)}`
}
export function errorMessage(error: unknown) {
  const message = error instanceof Error ? error.message : '操作未完成，请稍后重试。'
  return message.replace(/\bBearer\s+[^\s,;"']+/gi, 'Bearer [已隐藏]')
    .replace(/\bsk-[A-Za-z0-9_-]+/g, '[密钥已隐藏]').slice(0, 600)
}
export function safeArtifactUrl(value: string | undefined, origin: string) {
  if (!value) return undefined
  try {
    const url = new URL(value, origin)
    return url.origin === origin && url.pathname.startsWith('/api/') && !url.username && !url.password
      ? `${url.pathname}${url.search}` : undefined
  } catch { return undefined }
}
export function validScore(result: TestResult): result is TestResult & { score: number } {
  return ['passed', 'failed', 'review'].includes(result.status) && typeof result.score === 'number'
    && Number.isFinite(result.score) && result.score >= 0 && result.score <= 100
}
export interface ResultOutcome {
  title: string; detail: string; badge: string; tone: 'good' | 'warning' | 'bad' | 'neutral'
}
const metric = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value) && value >= 0
export const validRatio = (value: unknown): value is number => metric(value) && value <= 1
export function percentage(value: number | null | undefined): string {
  if (!validRatio(value)) return '未提供'
  return value > 0 && value < 0.001 ? '<0.1%' : `${number(value * 100, 1)}%`
}
function sampleText(fp: FingerprintResult | null | undefined): string {
  const count = metric(fp?.used_outputs) ? fp!.used_outputs! : null
  const total = fp?.diagnostics?.length
  return count === null ? '有效样本数未记录' : total ? `${count}/${total} 份样本有效` : `${count} 份有效样本`
}
/** 指纹结论：Dubias 给库内排名和置信度，ModelTrace 给匹配或拒判；两个都跑时以 Dubias 为主、附 ModelTrace。 */
export function fingerprintOutcome(fp: FingerprintResult | null | undefined, reason = ''): ResultOutcome {
  if (fp?.engine === 'both') {
    const first = fingerprintOutcome(fp.dubias, '')
    const second = fingerprintOutcome(fp.modeltrace, '')
    return { title: `${first.title}；ModelTrace：${second.badge}`, detail: `Dubias：${first.detail}\nModelTrace：${second.title}。`, badge: first.badge, tone: first.tone }
  }
  const samples = sampleText(fp)
  if (fp?.engine === 'dubias') {
    if (fp.verdict === 'ranked') return {
      title: fp.name ? `库内最像：${fp.name}` : '已排名，型号未记录',
      detail: `${fp.family ? `${fp.family} 家族 · ` : ''}库内置信度 ${percentage(fp.probability)} · ${samples}；置信度只在参考库模型之间分配，不是身份证明。`, badge: '已排名', tone: 'good',
    }
    if (fp.verdict === 'partial') return { title: fp.name ? `部分排名：最像 ${fp.name}` : '部分排名', detail: `${samples}；三条回答都有效才给置信度。`, badge: '部分排名', tone: 'warning' }
    if (fp.verdict === 'not_model') return { title: '不像语言模型的回答', detail: fp.reason || '相邻数字的变化方式不像语言模型，没有给出排名。', badge: '序列异常', tone: 'warning' }
    if (fp.verdict === 'insufficient') return { title: '样本不足，无法判定', detail: `${samples}。${fp.reason || reason || '有效回答不足，不能排名。'}`, badge: '样本不足', tone: 'warning' }
    return { title: '未记录指纹结论', detail: '这条记录缺少排名信息，可展开原始回答与请求记录核查。', badge: '数据缺失', tone: 'warning' }
  }
  if (fp?.verdict === 'matched') return {
    title: fp.name ? `参考库匹配：${fp.name}` : '参考库已匹配，型号未记录',
    detail: `分布相似度 ${percentage(fp.score)} · ${samples}；不等于模型身份认证。`, badge: '已匹配', tone: 'good',
  }
  if (fp?.verdict === 'unknown') {
    const top = fp.candidates?.[0]
    return { title: '未匹配到参考型号', detail: `${fp.reason || reason || '未通过参考库匹配阈值。'} ${samples}。${top ? `首位候选 ${top.name}（未被接受为匹配）。` : ''}`, badge: '未匹配', tone: 'warning' }
  }
  if (fp?.verdict === 'insufficient') return { title: '样本不足，无法判定', detail: `${samples}。${fp.reason || reason || '未获得足够的有效整数，不能进行归因。'}`, badge: '样本不足', tone: 'warning' }
  return { title: '未记录指纹结论', detail: '这条记录缺少归因信息，可展开原始回答与请求记录核查。', badge: '数据缺失', tone: 'warning' }
}
export function resultOutcome(result: TestResult): ResultOutcome {
  const reason = result.reason || ''
  if (result.status === 'error') return { title: '请求失败', detail: reason || '没有获得可用响应，不计为答错。', badge: '请求错误', tone: 'bad' }
  if (result.status === 'unsupported') return { title: '不支持此测试', detail: reason || '该项为 N/A，不计零分。', badge: '不支持', tone: 'neutral' }
  if (result.status === 'cancelled') return { title: '已取消', detail: reason || '未形成完整结果。', badge: '已取消', tone: 'neutral' }
  if (result.module === 'fingerprint') return fingerprintOutcome(result.fingerprint, reason)
  if (result.module === 'speed') {
    const m = result.metrics
    const details = [metric(m.first_text_ms) ? `首文本 ${number(m.first_text_ms, 1)} ms` : '首文本延迟未记录', metric(m.total_ms) ? `总耗时 ${number(m.total_ms / 1000, 2)} s` : '总耗时未记录']
    if (!metric(m.tokens_per_second)) details.push('没有完整的吞吐数据，不从字数推造 token 速度')
    return { title: metric(m.tokens_per_second) ? `${number(m.tokens_per_second, 1)} tok/s（端到端）` : '测速完成，吞吐未记录', detail: details.join(' · '), badge: '测速结果', tone: 'neutral' }
  }
  if (validScore(result)) return { title: `${result.status === 'review' ? '人工评分' : result.status === 'passed' ? '通过' : '未通过'} · ${number(result.score, 1)} / 100`, detail: reason || '请展开查看回答与判定依据。', badge: result.status === 'review' ? '已评分' : resultLabels[result.status], tone: result.status === 'failed' ? 'bad' : result.status === 'review' ? 'neutral' : 'good' }
  if (result.status === 'review') {
    const judge = result.judge
    if (metric(judge?.score) && judge.score <= 100) return { title: `裁判参考分：${number(judge.score, 1)} / 100`, detail: `${judge.reason || '裁判已提供参考意见。'} 仍需人工复核，不作为客观通过率。`, badge: '待人工复核', tone: 'warning' }
    return { title: result.artifact_url ? '作品已生成，待人工评分' : '需要人工核查', detail: judge?.error || reason || '该项没有客观自动评分，不能视为零分。', badge: '待评审', tone: 'warning' }
  }
  return { title: result.status === 'passed' ? '已通过，未记录数值分数' : result.status === 'failed' ? '未通过' : '观测已完成', detail: reason || '此项未提供数值分数，请查看记录中的原始证据。', badge: resultLabels[result.status], tone: result.status === 'failed' ? 'bad' : 'neutral' }
}
function combinedOutcome(rows: TestResult[]): ResultOutcome {
  if (!rows.length) return { title: '尚无结果', detail: '没有已返回的结果记录。', badge: '等待结果', tone: 'neutral' }
  if (rows.length === 1) return resultOutcome(rows[0]!)
  const counts = new Map<string, number>()
  rows.forEach(row => { const title = resultOutcome(row).title; counts.set(title, (counts.get(title) || 0) + 1) })
  return { title: [...counts].map(([title, count]) => `${title}${count > 1 ? `（${count} 次）` : ''}`).join('；'), detail: `共 ${rows.length} 项结果，逐次证据见下方详情。`, badge: '结果汇总', tone: 'neutral' }
}
export function modelOverview(results: TestResult[]) {
  const objective = results.filter(r => !['fingerprint', 'speed', 'svg'].includes(r.module) && ['passed', 'failed'].includes(r.status))
  const objectivePassed = objective.filter(r => r.status === 'passed').length
  const fingerprints = results.filter(r => r.module === 'fingerprint')
  const successful = results.filter(r => !['error', 'unsupported', 'cancelled'].includes(r.status))
  const mean = (values: (number | null | undefined)[]) => { const recorded = values.filter(metric); return recorded.length ? recorded.reduce((sum, n) => sum + n, 0) / recorded.length : null }
  const times = results.map(r => r.metrics.total_ms).filter(metric)
  const primary = fingerprints.length ? combinedOutcome(fingerprints) : combinedOutcome(results)
  return {
    objectiveTotal: objective.length, objectivePassed, objectiveRate: objective.length ? objectivePassed * 100 / objective.length : null,
    errorCount: results.filter(r => r.status === 'error').length,
    unsupportedCount: results.filter(r => r.status === 'unsupported').length,
    reviewCount: results.filter(r => !['fingerprint', 'speed'].includes(r.module) && r.status === 'review' && !validScore(r)).length,
    headline: objective.length ? `已通过 ${objectivePassed}/${objective.length} 项客观测试` : primary.title,
    detail: objective.length ? '仅统计已返回的客观判定；指纹、测速、人工评分与裁判意见不混入通过率。' : primary.detail,
    fingerprints, firstTextMs: mean(successful.map(r => r.metrics.first_text_ms)), throughput: mean(successful.map(r => r.metrics.tokens_per_second)),
    totalMs: times.length ? times.reduce((sum, n) => sum + n, 0) : null,
  }
}
export interface CategoryComparison {
  module: string; commonCases: number; availableCases: number; kind: 'score' | 'observation'; resultCount: number
  models: { model: string; score: number | null; scoredCases: number; outcome: ResultOutcome }[]
}
export function categoryComparison(results: TestResult[], models: string[], modules: string[]): CategoryComparison[] {
  return modules.map(module => {
    const rows = results.filter(result => result.module === module && models.includes(result.model))
    const kind = ['fingerprint', 'speed'].includes(module) ? 'observation' : 'score'
    const maps = models.map(model => {
      const cases = new Map<string, number[]>()
      rows.filter(row => kind === 'score' && row.model === model && validScore(row)).forEach(row => {
        const scores = cases.get(row.case_id) || []
        scores.push(row.score as number)
        cases.set(row.case_id, scores)
      })
      return cases
    })
    const common = maps.length ? [...maps[0]!.keys()].filter(id => maps.every(map => map.has(id))) : []
    return {
      module, kind, resultCount: rows.length, commonCases: common.length, availableCases: new Set(rows.map(row => row.case_id)).size,
      models: models.map((model, index) => {
        const own = rows.filter(r => r.model === model)
        let outcome = combinedOutcome(own)
        if (kind === 'score' && !common.length && own.some(validScore)) outcome = { ...outcome, title: '暂无共同计分题', detail: outcome.title }
        return {
          model, scoredCases: maps[index]!.size, outcome,
          score: common.length ? common.reduce((sum, id) => {
            const scores = maps[index]!.get(id)!
            return sum + scores.reduce((total, score) => total + score, 0) / scores.length
          }, 0) / common.length : null,
        }
      }),
    }
  })
}

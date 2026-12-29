import { describe, expect, it } from 'vitest'
import { categoryComparison, displayStatus, errorMessage, maskedCredential, modelOverview, percentage, resultOutcome, safeArtifactUrl, validRatio, validScore } from './utils'
import type { TestResult } from './types'
const result = (model: string, caseId: string, score: number | null, status: TestResult['status'] = 'passed'): TestResult => ({
  id: `${model}-${caseId}`, model, case_id: caseId, module: 'reasoning', title: caseId,
  score, status, max_score: 100, answer: '', reason: '', metrics: {},
})

describe('共同题分类评分', () => {
  it('只比较各模型共同有效评分的题目', () => {
    const rows = [result('a', 'common', 80), result('a', 'exclusive', 100), result('b', 'common', 60), result('b', 'exclusive', null, 'unsupported')]
    const [category] = categoryComparison(rows, ['a', 'b'], ['reasoning'])
    expect(category?.commonCases).toBe(1)
    expect(category?.availableCases).toBe(2)
    expect(category?.models.map(item => item.score)).toEqual([80, 60])
  })
  it('先按题平均重复结果，防止重复次数改变题目权重', () => {
    const rows = [result('a', 'one', 100), result('a', 'one', 0), result('a', 'two', 100), result('b', 'one', 70), result('b', 'two', 10)]
    const [category] = categoryComparison(rows, ['a', 'b'], ['reasoning'])
    expect(category?.models.map(item => item.score)).toEqual([75, 40])
  })
  it('没有共同题显示 null，而非虚假的 0 分', () => {
    const [category] = categoryComparison([result('a', 'one', 90), result('b', 'two', 70)], ['a', 'b'], ['reasoning'])
    expect(category?.commonCases).toBe(0)
    expect(category?.models.map(item => item.score)).toEqual([null, null])
  })
  it('请求错误、不支持、取消不纳入能力分，即使错误携带数值', () => {
    for (const status of ['error', 'unsupported', 'cancelled'] as const) expect(validScore(result('a', 'one', 0, status))).toBe(false)
    expect(validScore(result('a', 'one', 0, 'failed'))).toBe(true)
    expect(validScore(result('a', 'one', null, 'review'))).toBe(false)
    expect(validScore(result('a', 'one', 75, 'review'))).toBe(true)
  })
  it('排除越界及非有限分数', () => {
    for (const score of [NaN, Infinity, -1, 101]) expect(validScore(result('a', 'one', score))).toBe(false)
  })
  it('筛掉未参与对比的模型与其他分类', () => {
    const rows = [result('a', 'one', 90), result('b', 'one', 20), { ...result('a', 'other', 30), module: 'coding' }]
    expect(categoryComparison(rows, ['a'], ['reasoning'])[0]?.models[0]?.score).toBe(90)
    expect(categoryComparison(rows, [], ['reasoning'])[0]?.commonCases).toBe(0)
  })
})

describe('不打分项目的明确结论', () => {
  const fingerprint = (verdict: 'matched' | 'unknown' | 'insufficient'): TestResult => ({
    ...result('mock-model', 'fingerprint', null, 'observed'), module: 'fingerprint',
    fingerprint: { verdict, name: verdict === 'matched' ? 'mock-reference' : null, score: verdict === 'matched' ? 0.852 : null, used_outputs: verdict === 'insufficient' ? 0 : 3,
      diagnostics: [0, 1, 2].map(index => ({ index, accepted: verdict !== 'insufficient', parsed_numbers: 320 })),
      candidates: verdict === 'insufficient' ? [] : [{ name: 'mock-reference', score: 0.852, engine_weight: 0.98 }], reason: '模拟参考库判断' },
  })
  it('外层没有分数，也要显示匹配型号、相似度和有效样本', () => {
    const outcome = resultOutcome(fingerprint('matched'))
    expect(outcome.title).toBe('库内最像：mock-reference')
    expect(outcome.detail).toContain('85.2%')
    expect(outcome.detail).toContain('3/3')
    expect(outcome.detail).toContain('不等于模型身份认证')
    expect(outcome.badge).toBe('已匹配')
  })
  it('拒判不把高分候选当成匹配结论', () => {
    const row = fingerprint('unknown')
    row.fingerprint!.candidates![0]!.score = 0.999
    const outcome = resultOutcome(row)
    expect(outcome.title).toBe('未匹配到参考型号')
    expect(outcome.detail).toContain('未被接受为匹配')
    expect(outcome.tone).toBe('warning')
  })
  it('样本不足与旧记录缺失数据明确区分', () => {
    expect(resultOutcome(fingerprint('insufficient')).title).toContain('样本不足')
    expect(resultOutcome(fingerprint('insufficient')).detail).toContain('0/3')
    expect(resultOutcome({ ...fingerprint('matched'), fingerprint: null }).title).toBe('未记录指纹结论')
  })
  it('错误状态优先于遗留的匹配字段', () => {
    expect(resultOutcome({ ...fingerprint('matched'), status: 'error', reason: '测试断线' })).toMatchObject({ title: '请求失败', detail: '测试断线' })
  })
  it('单模型分类结果不因没有分数而只剩横线', () => {
    const row = categoryComparison([fingerprint('matched')], ['mock-model'], ['fingerprint'])[0]!
    expect(row.kind).toBe('observation')
    expect(row.resultCount).toBe(1)
    expect(row.models[0]!.score).toBeNull()
    expect(row.models[0]!.outcome.title).toContain('mock-reference')
  })
  it('多次指纹结论保留分歧，不平均成身份概率', () => {
    const rows = [fingerprint('matched'), fingerprint('unknown')]
    const category = categoryComparison(rows, ['mock-model'], ['fingerprint'])[0]!
    expect(category.models[0]!.outcome.title).toContain('库内最像')
    expect(category.models[0]!.outcome.title).toContain('未匹配')
    expect(category.models[0]!.score).toBeNull()
  })
  it('测速显示实测数值，缺少吞吐数据时明确说明', () => {
    const speed: TestResult = { ...result('m', 'speed', null, 'observed'), module: 'speed', metrics: { tokens_per_second: 8.2, first_text_ms: 10500, total_ms: 18000 } }
    expect(resultOutcome(speed).title).toContain('8.2 tok/s')
    expect(resultOutcome(speed).detail).toContain('10,500 ms')
    expect(resultOutcome({ ...speed, metrics: {} }).title).toContain('吞吐未记录')
    expect(resultOutcome({ ...speed, metrics: { tokens_per_second: 0 } }).title).toContain('0 tok/s')
  })
  it('SVG 裁判给参考分，不能冒充人工或客观判分', () => {
    const svg: TestResult = { ...result('m', 'svg', null, 'review'), module: 'svg', artifact_url: '/api/artifact', judge: { score: 75, reason: '模拟评语' } }
    expect(resultOutcome(svg)).toMatchObject({ title: '裁判参考分：75 / 100', badge: '待人工复核' })
    expect(resultOutcome({ ...svg, judge: undefined }).title).toBe('作品已生成，待人工评分')
    expect(resultOutcome({ ...svg, score: 0 }).title).toBe('人工评分 · 0 / 100')
  })
  it.each(['passed', 'failed', 'error', 'unsupported', 'review', 'cancelled', 'observed', 'truncated'] as const)('%s 状态都有结果文字', status => {
    const outcome = resultOutcome(result('m', 'x', null, status))
    expect(outcome.title.length).toBeGreaterThan(1)
    expect(outcome.title).not.toBe('—')
    expect(outcome.detail.length).toBeGreaterThan(1)
  })
  it('客观通过率排除观测、人工、裁判、不支持和请求错误', () => {
    const rows = [result('m', 'a', 100), result('m', 'b', 0, 'failed'), fingerprint('matched'), { ...result('m', 's', 99, 'review'), module: 'svg' }, result('m', 'e', null, 'error'), result('m', 'n', null, 'unsupported')]
    expect(modelOverview(rows)).toMatchObject({ objectiveTotal: 2, objectivePassed: 1, objectiveRate: 50, errorCount: 1, unsupportedCount: 1 })
    expect(modelOverview([fingerprint('matched')])).toMatchObject({ objectiveRate: null, headline: '库内最像：mock-reference' })
    expect(modelOverview([])).toMatchObject({ objectiveRate: null, firstTextMs: null, throughput: null, totalMs: null })
  })
  it('性能均值排除失败请求，累计耗时包括已记录失败尝试', () => {
    const rows = [{ ...result('m', 'a', 100), metrics: { first_text_ms: 100, tokens_per_second: 10, total_ms: 300 } }, { ...result('m', 'b', 0, 'failed'), metrics: { first_text_ms: 300, tokens_per_second: 20, total_ms: 500 } }, { ...result('m', 'e', null, 'error'), metrics: { first_text_ms: 900, tokens_per_second: 90, total_ms: 700 } }]
    expect(modelOverview(rows)).toMatchObject({ firstTextMs: 200, throughput: 15, totalMs: 1500 })
  })
  it('非法百分比不当成零或满分，非零极小权重不抹成零', () => {
    for (const value of [undefined, null, NaN, Infinity, -1, 1.1]) expect(percentage(value)).toBe('未提供')
    expect(percentage(0.00001)).toBe('<0.1%')
    expect(percentage(0)).toBe('0%')
    expect(validRatio('1')).toBe(false)
  })
})

describe('输出截断与跨条件比较', () => {
  const legacy = { ...result('m', 'x', 0, 'failed'), reason: '回答达到输出上限，不能按完整答案判分' }
  it('只有明确的旧版原判可重新解释，保留原始记录，计分、通过率、性能使用展示口径', () => {
    const cap = { ...legacy, metrics: { total_ms: 500, tokens_per_second: 80 } }
    const fresh = result('m', 'new', null, 'truncated')
    const explicit = { ...legacy, reason: '简要说明', display_status: 'truncated' as const }
    for (const item of [cap, fresh, explicit]) {
      expect(displayStatus(item)).toBe('truncated')
      expect(validScore(item)).toBe(false)
      expect(categoryComparison([item], ['m'], ['reasoning'])[0]!.models[0]!.score).toBeNull()
    }
    expect(resultOutcome(cap).title).toBe('输出截断 · 原判 0 分')
    expect(resultOutcome(fresh).title).toBe('输出截断')
    expect(cap).toMatchObject({ status: 'failed', score: 0 })
    expect(modelOverview([cap, fresh, explicit, result('m', 'pass', 100)])).toMatchObject({
      objectiveTotal: 1, objectiveRate: 100, truncatedCount: 3, throughput: null, totalMs: 500,
    })
  })
  it('不按 token 数、关键词、拦截、专用探测或异常状态猜测截断', () => {
    const variants: TestResult[] = [
      { ...legacy, reason: '答案被截断或拦截，不能用部分内容判定通过', metrics: { output_tokens: 8192 }, output_limit: 8192 },
      { ...legacy, reason: '输出上限参数无效' }, { ...legacy, finish_reason: 'content_filter' },
      { ...legacy, case_id: 'compatibility.degrade' }, { ...legacy, module: 'speed' },
      { ...legacy, module: 'fingerprint' }, { ...legacy, score_source: 'human' },
      { ...legacy, status: 'error' }, { ...legacy, display_status: 'failed' },
    ]
    for (const item of variants) expect(displayStatus(item)).toBe(item.status)
  })
  it('同题跨模型仅对等价条件计分，列出缺失和差异', () => {
    const a = { ...result('a', 'one', 100), output_limit: 8192, case_hash: 'a', score_source: 'rules', scoring_version: 'v3' }
    const b = { ...a, model: 'b', score: 50 }
    const [row] = categoryComparison([a, { ...b, output_limit: 32768, case_hash: 'b', score_source: 'human', scoring_version: 'v2' }], ['a', 'b'], ['reasoning'], { a: 'low' })
    expect(row!.commonCases).toBe(0)
    expect(row!.models.map(item => item.score)).toEqual([null, null])
    expect(row!.excluded?.[0]).toContain('题目、上限、推理档位、评分来源、评分版本不同')
    expect(categoryComparison([a, b], ['a', 'b'], ['reasoning'])[0]!.commonCases).toBe(1)
    const mismatch = categoryComparison([{ ...a, protocol: 'chat' }, { ...b, protocol: 'responses' }], ['a', 'b'], ['reasoning'])
    expect(mismatch[0]!.excluded?.[0]).toContain('协议不同')
  })
})

describe('安全展示辅助', () => {
  it('不直接显示意外返回的完整密钥', () => {
    expect(maskedCredential('sk-secret-12345678')).toBe('•••• 5678')
    expect(maskedCredential('1234')).toBe('••••')
    expect(maskedCredential('')).toBe('••••')
    expect(maskedCredential('sk-****5678')).toBe('sk-****5678')
    expect(maskedCredential('secret*not-masked-1234')).toBe('•••• 1234')
  })
  it('错误提示不回显常见 key 或 Bearer 凭据', () => {
    expect(errorMessage(new Error('bad sk-very-secret and Bearer abc.def'))).toBe('bad [密钥已隐藏] and Bearer [已隐藏]')
    expect(errorMessage(null)).toContain('操作未完成')
  })
  it('只允许同源 API 图像，拒绝脚本、外站和任意页面', () => {
    const origin = 'http://127.0.0.1:5173'
    expect(safeArtifactUrl('/api/runs/one/artifact.svg', origin)).toBe('/api/runs/one/artifact.svg')
    expect(safeArtifactUrl(`${origin}/api/artifact?x=1`, origin)).toBe('/api/artifact?x=1')
    for (const url of ['javascript:alert(1)', 'data:image/svg+xml,<svg/>', '//evil.test/api/a.svg', '/index.html', `${origin}/api/../index.html`, 'https://evil.test/api/a.svg']) expect(safeArtifactUrl(url, origin)).toBeUndefined()
  })
})


describe('Dubias 与双引擎报告', () => {
  const dubias = (verdict: 'ranked' | 'partial' | 'not_model' | 'insufficient'): TestResult => ({
    id: 'fp-d', model: 'mock-model', case_id: 'fingerprint.modeltrace', title: '指纹', module: 'fingerprint', status: 'observed',
    score: null, max_score: 100, answer: '', reason: '', metrics: {},
    fingerprint: { engine: 'dubias', verdict, name: verdict === 'ranked' || verdict === 'partial' ? 'claude-opus-5' : null, family: 'Claude', probability: verdict === 'ranked' ? 0.93 : null, used_outputs: 3, reference_models: 84,
      candidates: [{ id: 'claude-opus-5', name: 'claude-opus-5', family: 'Claude', score: 2.1, probability: verdict === 'ranked' ? 0.93 : null }],
      diagnostics: [0, 1, 2].map(index => ({ index, accepted: true, parsed_numbers: 300, minimum_numbers: 165, expected_count: 300 })),
      tokenizer: { verdict: 'exact', top: { id: 'o200k', series: 'o200k_base', lab: 'OpenAI', exact: 0.99, related: 0.01, matched: 11, compared: 11 }, confidence: 0.99, claim: { expected: [], vendor: 'Anthropic', first_party: true, probability: 0.01, status: 'inconsistent' }, classes: [], requests: 13, steps: [] } },
  })
  it('Dubias 结论写明库内置信度且不说成身份证明', () => {
    const outcome = resultOutcome(dubias('ranked'))
    expect(outcome.title).toBe('库内最像：claude-opus-5')
    expect(outcome.detail).toContain('93%')
    expect(outcome.detail).toContain('不是身份证明')
    expect(resultOutcome(dubias('partial')).badge).toBe('部分排名')
    expect(resultOutcome(dubias('not_model')).title).toBe('不像语言模型的回答')
  })
  it('两个都跑时以 Dubias 为主并附 ModelTrace', () => {
    const row = dubias('ranked')
    row.fingerprint = { engine: 'both', dubias: row.fingerprint!, modeltrace: { verdict: 'unknown', name: null, reason: '库外', candidates: [] } }
    const outcome = resultOutcome(row)
    expect(outcome.title).toContain('库内最像：claude-opus-5')
    expect(outcome.title).toContain('ModelTrace：未匹配')
  })
  it('报告组件渲染 Dubias 候选与分词器核对', async () => {
    const { createSSRApp } = await import('vue')
    const { renderToString } = await import('@vue/server-renderer')
    const { default: FingerprintReport } = await import('./components/FingerprintReport.vue')
    const html = await renderToString(createSSRApp(FingerprintReport, { result: dubias('ranked') }))
    expect(html).toContain('库内候选')
    expect(html).toContain('claude-opus-5')
    expect(html).toContain('分词器：o200k_base')
    expect(html).toContain('与所填模型不一致')
  })
})

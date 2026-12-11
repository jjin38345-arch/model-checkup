import { afterEach, describe, expect, it, vi } from 'vitest'
import { createSSRApp } from 'vue'
import { renderToString } from '@vue/server-renderer'
import FingerprintReport from './components/FingerprintReport.vue'
import ReportSummary from './components/ReportSummary.vue'
import ResultItem from './components/ResultItem.vue'
import type { RunDetail, TestResult } from './types'

const fingerprint = (): TestResult => ({
  id: 'fixture-fp', model: 'mock-requested', case_id: 'fingerprint.modeltrace', title: '指纹模拟结果', module: 'fingerprint',
  status: 'observed', score: null, max_score: 100, answer: 'SIMULATED OUTPUT', reason: '模拟参考库匹配', metrics: {},
  fingerprint: { verdict: 'matched', name: 'mock-reference', score: 0.85, used_outputs: 3,
    candidates: [{ name: 'mock-reference', score: 0.85, engine_weight: 0.98 }, { name: 'mock-other', score: 0.81, engine_weight: 0.00001 }],
    diagnostics: [0, 1, 2].map(index => ({ index, accepted: true, parsed_numbers: 320, minimum_numbers: 176, expected_count: 320 })),
  },
})
const run = (results: TestResult[]): RunDetail => ({
  id: 'fixture-run', status: 'completed', created_at: '2026-01-01T00:00:00Z', models: ['mock-requested'], total: results.length, completed: results.length,
  config: { profile_id: 'fixture-profile', models: ['mock-requested'], case_ids: results.map(r => r.case_id), repeats: 1, max_output_tokens: 1024, concurrency: 1, context_size: 4096 },
  fingerprint_version: 'fixture-only', results,
})
afterEach(() => vi.unstubAllGlobals())

describe('无需展开即可阅读的检测总览', () => {
  it('指纹单项直接显示结论与候选，而非共同题 0/1 或空分数', async () => {
    const html = await renderToString(createSSRApp(ReportSummary, { run: run([fingerprint()]) }))
    expect(html).toContain('参考库匹配：mock-reference')
    expect(html).toContain('85%')
    expect(html).toContain('3/3')
    expect(html).toContain('候选归因权重')
    expect(html).not.toContain('客观题通过率')
    expect(html).not.toContain('完美匹配')
  })
  it('高权重但拒判的结果不会显示成匹配成功', async () => {
    const result = fingerprint()
    result.fingerprint = { verdict: 'unknown', name: null, reason: '未通过绝对阈值', candidates: [{ name: 'mock-other', engine_weight: 1, score: 0.99 }] }
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    expect(html).toContain('未匹配到参考型号')
    expect(html).not.toContain('参考库匹配：')
    expect(html).toContain('未通过绝对阈值')
  })
  it('异常结果不渲染残留的匹配名称或候选图', async () => {
    const result = { ...fingerprint(), status: 'error' as const, reason: '模拟断线' }
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    expect(html).toContain('请求失败')
    expect(html).not.toContain('mock-reference')
    expect(html).not.toContain('candidate-track')
  })
  it('样本不足直接说明原因并展示三个样本诊断', async () => {
    const result = fingerprint()
    result.fingerprint = { verdict: 'insufficient', used_outputs: 0, reason: '有效整数不足', diagnostics: [0, 1, 2].map(index => ({ index, accepted: false, parsed_numbers: 3, minimum_numbers: 176 })) }
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    expect(html).toContain('样本不足，无法判定')
    expect(html).toContain('有效整数不足')
    expect(html).toContain('样本 3')
    expect(html).toContain('未达要求')
  })
  it('候选文本转义，非法权重不生成百分比条', async () => {
    const result = fingerprint()
    result.fingerprint!.candidates = [{ name: '<img src=x onerror=alert(1)>', engine_weight: NaN, score: 2 }]
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    expect(html).toContain('&lt;img')
    expect(html).not.toContain('<img src=x')
    expect(html).not.toContain('width:NaN')
    expect(html).toContain('未提供')
  })
  it('客观通过率不冒充综合真实性，观察失败仍然可见', async () => {
    const objective: TestResult = { ...fingerprint(), id: 'objective', case_id: 'ability.one', title: '模拟客观题', module: 'ability', status: 'passed', score: 100, fingerprint: undefined }
    const unknown = fingerprint()
    unknown.fingerprint!.verdict = 'unknown'
    unknown.fingerprint!.name = null
    const html = await renderToString(createSSRApp(ReportSummary, { run: run([objective, unknown]) }))
    expect(html).toContain('客观题通过率')
    expect(html).toContain('未匹配到参考型号')
    expect(html).not.toContain('完美匹配')
    expect(html).toContain('未记录')
  })
  it('收起的逐项结果标题中已有明确结论', async () => {
    vi.stubGlobal('window', { location: { origin: 'http://modelbench-test.localhost:5173' } })
    const html = await renderToString(createSSRApp(ResultItem, { result: fingerprint(), runId: 'fixture-run', moduleName: '模型指纹' }))
    const firstSummary = html.slice(0, html.indexOf('</summary>'))
    expect(firstSummary).toContain('参考库匹配：mock-reference')
    expect(firstSummary).not.toContain('result-score')
    expect(html).toContain('指纹原始数据')
  })
})

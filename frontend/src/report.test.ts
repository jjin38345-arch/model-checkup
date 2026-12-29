import { afterEach, describe, expect, it, vi } from 'vitest'
import { computed, createSSRApp, effectScope, getCurrentInstance, nextTick, onServerPrefetch, ref, shallowRef } from 'vue'
import { renderToString } from '@vue/server-renderer'
import ArtifactPreview from './components/ArtifactPreview.vue'
import FingerprintReport from './components/FingerprintReport.vue'
import ReportSummary from './components/ReportSummary.vue'
import ResultItem from './components/ResultItem.vue'
import RunResults from './components/RunResults.vue'
import type { Profile, RunDetail, TestResult } from './types'
import { isLive, resultOutcome, retestDraft } from './utils'
import { api, ApiError } from './api'
import { elapsedLabel, mergeRunSummary, previewLaunch, useResultDetail, useRunReport } from './useRunReport'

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
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals() })

/** 注入轻摘要，按需在服务端渲染前触发组件自身的预览逻辑，不发起测试。 */
async function renderReport(value: RunDetail, action?: 'retry' | 'rerun', profiles: Profile[] = []) {
  vi.spyOn(await import('./useRunReport'), 'useRunReport').mockImplementationOnce(() => {
    if (action) {
      const instance = getCurrentInstance() as unknown as { setupState: { prepare: (kind: 'retry' | 'rerun') => Promise<void> } }
      onServerPrefetch(() => instance.setupState.prepare(action))
    }
    return {
      run: shallowRef<RunDetail | null>(value), live: computed(() => isLive(value.status)), loading: ref(false),
      error: ref(''), phase: ref(''), elapsed: computed(() => '00:01'), streamState: ref('connected' as const),
      refresh: async () => {},
    }
  })
  return renderToString(createSSRApp(RunResults, { id: value.id, catalog: null, profiles }))
}

describe('作品中的校验码只作静态文字提示', () => {
  it.each([
    [true, '静态文字中已找到'],
    [false, '静态文字中未找到'],
    [null, '未核验静态文字'],
    [undefined, '未核验静态文字'],
  ] as const)('使用结构化结果 %s，旧记录不猜测成功', async (found, message) => {
    vi.stubGlobal('window', { location: { origin: 'http://modelbench-test.localhost:5173' } })
    const result: TestResult = {
      ...fingerprint(), module: 'svg', case_id: 'svg.pelican', title: '动画', status: 'review', fingerprint: undefined,
      reason: '待人工检查', watermark_code: 'ABC234', watermark_text_found: found,
      artifact_url: '/api/runs/fixture-run/results/fixture-fp/artifact.html',
    }
    const folded = await renderToString(createSSRApp(ResultItem, { result, runId: 'fixture-run', moduleName: '作品' }))
    expect(folded).not.toContain('<iframe')
    expect(folded).not.toContain(result.artifact_url)
    const html = await renderToString(createSSRApp(ArtifactPreview, { result, runId: 'fixture-run' }))
    expect(html).toContain('ABC234')
    expect(html).toContain(message)
    expect(html).not.toContain('已出现在作品中')
    expect(html).toContain('HTML 动画不调用模型裁判，只能人工评审')
    expect(html).toContain('sandbox="allow-scripts"')
    expect(html).not.toContain('allow-same-origin')
  })
})

describe('无需展开即可阅读的检测总览', () => {
  it('指纹单项直接显示结论与候选，而非共同题 0/1 或空分数', async () => {
    const html = await renderToString(createSSRApp(ReportSummary, { run: run([fingerprint()]) }))
    expect(html).toContain('库内最像：mock-reference')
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
    expect(html).not.toContain('库内最像：')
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
    expect(firstSummary).toContain('库内最像：mock-reference')
    expect(firstSummary).not.toContain('result-score')
    expect(html).not.toContain('指纹原始数据')
    expect(html).not.toContain('SIMULATED OUTPUT')
  })
})


describe('补采后的逐样本诊断', () => {
  it('Dubias 与 ModelTrace 都按实际尝试数渲染，不把六次尝试截成三行', async () => {
    const base = fingerprint()
    const diagnostics = [
      { index: 0, accepted: false, parsed_numbers: 3, minimum_numbers: 176, expected_count: 320, reason: '拒答' },
      { index: 1, accepted: true, parsed_numbers: 320, minimum_numbers: 176, expected_count: 320, reason: '有效' },
      { index: 2, accepted: true, parsed_numbers: 320, minimum_numbers: 176, expected_count: 320, reason: '有效' },
      { index: 3, accepted: true, parsed_numbers: 320, minimum_numbers: 176, expected_count: 320, reason: '有效' },
    ]
    const dubias = { ...base, fingerprint: { ...base.fingerprint, engine: 'dubias' as const, verdict: 'ranked' as const, name: 'claude-opus-5', probability: 0.9, diagnostics } }
    const trace = { ...base, fingerprint: { ...base.fingerprint, diagnostics } }
    for (const [result, label] of [[dubias, 'Dubias'], [trace, 'ModelTrace']] as const) {
      const html = await renderToString(createSSRApp(FingerprintReport, { result }))
      expect(html).toContain('样本 4')
      if (label === 'Dubias') expect(html).toContain('尝试 4 条')
      expect(html).not.toContain('三个样本')
      expect(label).toBeTruthy()
    }
    expect(resultOutcome(dubias).detail).toContain('3/4')
  })
  it('旧记录无逐样本诊断仍显示三条未记录占位', async () => {
    const result = fingerprint()
    result.fingerprint = { ...result.fingerprint, diagnostics: undefined }
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    expect(html).toContain('样本 3')
    expect(html).not.toContain('样本 4')
    expect(html).toContain('未记录')
  })
})

const pelican = (): TestResult => ({ ...fingerprint(), module: 'svg', case_id: 'svg.pelican', title: '鹈鹕动画',
  status: 'truncated', score: null, fingerprint: undefined, reason: '输出达到上限', answer: '', detail_loaded: false })

describe('单题重测和沙箱边界', () => {
  it('保留原模型档位、来源、通用预算和自定义码，按实际请求上限回填；不携带其它题、模型或裁判', () => {
    const row = { ...pelican(), output_limit: 16384 }
    const source = run([row, fingerprint()])
    source.config.models.push('extra')
    source.config.repeats = 3
    source.config.case_output_limits = { 'svg.pelican': 32768 }
    source.config.reasoning_effort = { [row.model]: 'high', extra: 'low' }
    source.config.judge = { profile_id: 'judge', model: 'extra' }
    source.config.watermark = { mode: 'custom', value: 'MYCODE' }
    source.config.watermark_code = 'MYCODE'
    const draft = retestDraft(source, row)
    expect(draft).toEqual({ runId: source.id, resultId: row.id, outputLimit: 16384, config: {
      source_run_id: source.id, source_result_id: row.id, profile_id: source.config.profile_id, models: [row.model],
      case_ids: [row.case_id], repeats: 1, concurrency: 1, context_size: 4096, max_output_tokens: 1024,
      reasoning_effort: { [row.model]: 'high' }, case_output_limits: { 'svg.pelican': 16384 }, watermark: source.config.watermark,
    } })
    expect(draft.config.watermark).not.toBe(source.config.watermark)
    expect(source.config.repeats).toBe(3)
    const nonPelican = retestDraft(source, fingerprint()).config
    expect(nonPelican).not.toHaveProperty('case_output_limits')
    expect(nonPelican).not.toHaveProperty('watermark')
  })
  it('旧报告还原 8192，随机码不沿用，保留模型原有特殊名称', () => {
    const row = { ...pelican(), model: '__proto__' }
    const source = run([row])
    source.config.watermark_code = 'RANDOM'
    source.config.reasoning_effort = { ['__proto__']: 'low' }
    const { config } = retestDraft(source, row)
    expect(config.case_output_limits).toEqual({ 'svg.pelican': 8192 })
    expect(config.watermark).toEqual({ mode: 'random', value: '' })
    expect(config.watermark_code).toBeUndefined()
    expect(config.reasoning_effort?.['__proto__']).toBe('low')
  })
  it('旧截断首屏给出原判、额度和单题修复，不挂载部分作品', async () => {
    const row = { ...pelican(), status: 'failed' as const, display_status: 'truncated' as const, score: 0,
      artifact_url: '/api/runs/fixture-run/results/fixture-fp/artifact.html' }
    const html = await renderToString(createSSRApp(ReportSummary, { run: run([row]) }))
    for (const text of ['输出截断 · 原判 0 分', '8,192 tokens', '无法离线补回', '调整预算，只重测这题']) expect(html).toContain(text)
    expect(html).not.toContain('客观题通过率')
    const preview = await renderToString(createSSRApp(ArtifactPreview, { result: row, runId: 'fixture-run' }))
    expect(preview).not.toContain('<iframe')
  })
  it('拒绝预览其他报告或任意同源 API，SVG 只作为图像渲染', async () => {
    vi.stubGlobal('window', { location: { origin: 'http://mock.local' } })
    const render = (url: string) => renderToString(createSSRApp(ArtifactPreview, { runId: 'fixture-run',
      result: { ...pelican(), detail_loaded: true, status: 'review', artifact_url: url } }))
    for (const path of ['/api/runs/other/results/fixture-fp/artifact.html', '/api/backup', '//mock-external.test/api/document']) {
      const html = await render(path)
      expect(html).not.toContain('<iframe')
      expect(html).not.toContain('<img')
    }
    const svg = await render('/api/runs/fixture-run/results/fixture-fp/artifact.svg')
    expect(svg).toContain('<img')
    expect(svg).not.toContain('<iframe')
  })
  it('首屏优先定位非首模型的截断，并如实显示推理量与终止原因', async () => {
    const row = { ...pelican(), model: 'other', id: 'truncated', output_limit: 32768,
      metrics: { reasoning_tokens: 321, output_tokens: 402 }, finish_reason: 'length' }
    const html = await renderToString(createSSRApp(ReportSummary, { run: run([fingerprint(), row]) }))
    for (const text of ['32,768 tokens', '推理 321 tokens', '输出 402 tokens', 'length', '只重测这题']) expect(html).toContain(text)
  })
  it('双引擎保留各自版本和拒判结论，分词器单列，不猜测缺失的库规模', async () => {
    const result = fingerprint()
    result.fingerprint = { engine: 'both', dubias: { engine: 'dubias', version: 'db-abc', name: 'sample', verdict: 'partial', reference_models: 89 },
      modeltrace: { verdict: 'unknown', version: 'mt-abc', reason: '模拟阈值拒判' },
      tokenizer: { verdict: 'unknown', requests: 4, steps: [], classes: [], answered: 1 } }
    const html = await renderToString(createSSRApp(FingerprintReport, { result }))
    for (const text of ['db-abc', 'mt-abc', '89 个模型', '规模未记录', '库内最像：sample', '模拟阈值拒判', '分词器结果不参与指纹排名']) expect(html).toContain(text)
  })
})

describe('报告摘要订阅', () => {
  it('本轮补测从零推进，整份报告总量保持不变，终态保留各轮历史', async () => {
    const first = { ...pelican(), id: 'old', status: 'error' as const }
    const second = { ...first, id: 'other', repeat: 2 }
    const fixture: RunDetail = { ...run([first, second]), revision: 4, retry_history: [
      { at: '2026-01-02T00:00:00Z', items: 1, protocol: 'chat' },
      { at: '2026-01-03T00:00:00Z', items: 2, protocol: 'responses' },
    ] }
    const queued: RunDetail = { ...fixture, status: 'queued', retry_progress: { completed: 0, total: 2 } }
    const waiting = await renderReport(queued)
    expect(waiting).toContain('本轮补测已返回 0 / 2')
    expect(waiting).toContain('aria-valuenow="0"')
    const updated = mergeRunSummary(queued, { ...fixture, status: 'running', revision: 5, delta: true,
      results: [{ ...first, id: 'new' }], retry_progress: { completed: 1, total: 2 } })!
    const active = await renderReport(updated)
    expect(active).toContain('整份报告 2/2 项已返回')
    expect(active).toContain('本轮补测已返回 1 / 2')
    expect(active).toContain('aria-valuenow="50"')
    expect(active).toContain('aria-label="本轮补测已返回比例"')
    const done = await renderReport(mergeRunSummary(updated, { ...fixture, revision: 6 })!)
    expect(done).not.toContain('role="progressbar"')
    for (const label of ['第 1 次补测', '1 项 · chat', '第 2 次补测', '2 项 · responses']) expect(done).toContain(label)
    const initial = await renderReport({ ...run([first]), status: 'running', total: 4 })
    expect(initial).toContain('已返回 1 / 4')
    expect(initial).toContain('aria-valuenow="25"')
    expect(initial).not.toContain('本轮补测')
  })
  it('不预取单题；关闭后忽略迟到回答，替换后可手动重试，锁库时释放正文', async () => {
    const scope = effectScope()
    const row = ref(pelican())
    let delayed!: (value: TestResult) => void
    const read = vi.spyOn(api, 'result').mockRejectedValue(new Error('多余的详情请求'))
      .mockImplementationOnce(() => new Promise<TestResult>(resolve => { delayed = resolve }))
      .mockRejectedValueOnce(new Error('读取失败'))
      .mockResolvedValueOnce({ ...pelican(), id: 'new', answer: 'PARTIAL', detail_loaded: true })
    const wait = async () => { await nextTick(); await Promise.resolve(); await nextTick() }
    const state = scope.run(() => useResultDetail(() => 'run', () => row.value))!
    try {
      expect(read).not.toHaveBeenCalled()
      state.expanded.value = true
      await wait()
      expect(read).toHaveBeenCalledWith('run', row.value.id)
      state.expanded.value = false
      await wait()
      delayed({ ...pelican(), answer: '迟到', detail_loaded: true })
      await wait()
      expect(state.detail.value).toBeNull()
      row.value = { ...pelican(), id: 'new' }
      state.expanded.value = true
      await wait()
      expect(state.loadError.value).toBe('读取失败')
      state.retryDetail()
      await wait()
      expect(state.detail.value?.answer).toBe('PARTIAL')
    } finally { scope.stop() }
    expect(state.detail.value).toBeNull()
  })
  it('按模型、题目和轮次替换，保留其它引用和多轮汇总，不连接不连续的修订', () => {
    const first = { ...pelican(), id: 'old', repeat: 1 }
    const second = { ...first, id: 'second', repeat: 2 }
    const other = { ...first, id: 'other', model: 'demo' }
    const current = { ...run([first, second, other]), revision: 4, fingerprint_summary: [] }
    const changed = { ...first, id: 'new' }
    const delta = { ...run([changed]), delta: true, completed: 3, revision: 5 }
    const merged = mergeRunSummary(current, delta)!
    expect(merged.results).toEqual([changed, second, other])
    expect(merged.results[1]).toBe(second)
    expect(merged.fingerprint_summary).toBe(current.fingerprint_summary)
    const update = { ...delta, fingerprint_summary: [] }
    expect(mergeRunSummary(current, update)?.fingerprint_summary).toBe(update.fingerprint_summary)
    expect(mergeRunSummary(current, { ...delta, revision: 7 })).toBeNull()
    expect(mergeRunSummary(current, { ...delta, delta: false, revision: 2 })).toBeNull()
    expect(mergeRunSummary(current, { ...delta, completed: 1 })).toBeNull()
    expect(mergeRunSummary(null, delta)).toBeNull()
    const refreshed = mergeRunSummary({ ...current, status: 'running' }, { ...current, revision: 10, results: [{ ...first }, second, other] })
    expect(refreshed?.results[0]).toBe(first)
  })
  it('切换报告丢弃迟到快照，阶段事件不重读，跨修订重新取摘要，终态关闭订阅', async () => {
    const selected = ref('slow')
    const scope = effectScope()
    const stream = { close: vi.fn() } as unknown as EventSource
    vi.spyOn(api, 'events').mockReturnValue(stream)
    let delayed!: (value: RunDetail) => void
    const initial: RunDetail = { ...run([]), status: 'running', revision: 2, total: 2 }
    const full = vi.spyOn(api, 'run').mockRejectedValue(new Error('不应读取完整报告'))
    const summary = vi.spyOn(api, 'runSummary').mockRejectedValue(new Error('多余的摘要请求'))
      .mockImplementationOnce(() => new Promise<RunDetail>(resolve => { delayed = resolve }))
      .mockResolvedValueOnce(initial)
      .mockResolvedValueOnce({ ...initial, completed: 1, results: [pelican()], revision: 3, delta: true })
      .mockResolvedValueOnce({ ...run([pelican(), { ...fingerprint(), id: 'another' }]), revision: 7 })
    const wait = async () => { await nextTick(); await Promise.resolve(); await nextTick() }
    const notify = (type: string, revision: number) => stream.onmessage!({ data: JSON.stringify({ type, revision, phase: '等待上游' }) } as MessageEvent)
    try {
      const state = scope.run(() => useRunReport(() => selected.value))!
      selected.value = initial.id
      await wait()
      delayed({ ...run([]), id: 'slow' })
      await wait()
      expect(state.run.value?.id).toBe(initial.id)
      notify('phase', 2)
      expect(state.phase.value).toBe('等待上游')
      expect(summary).toHaveBeenCalledTimes(2)
      notify('update', 3)
      await wait()
      expect(summary).toHaveBeenLastCalledWith(initial.id, 2)
      expect(state.run.value?.results).toHaveLength(1)
      notify('done', 7)
      await wait()
      expect(summary).toHaveBeenLastCalledWith(initial.id)
      expect(state.run.value?.results).toHaveLength(2)
      expect(stream.close).toHaveBeenCalledTimes(1)
      expect(state.live.value).toBe(false)
      expect(full).not.toHaveBeenCalled()
    } finally { scope.stop() }
  })
  it('断线重连先用原修订补齐，发现跨版本增量则重取轻摘要，并清理重连计时器', async () => {
    const scope = effectScope()
    const stream = { close: vi.fn() } as unknown as EventSource
    vi.spyOn(api, 'events').mockReturnValue(stream)
    const first: RunDetail = { ...run([]), status: 'running', revision: 1, total: 2 }
    const final = { ...run([pelican(), { ...fingerprint(), id: 'another' }]), revision: 5 }
    const summary = vi.spyOn(api, 'runSummary').mockRejectedValue(new Error('多余的摘要请求'))
      .mockResolvedValueOnce(first)
      .mockResolvedValueOnce({ ...final, results: [], delta: true })
      .mockResolvedValueOnce(final)
    try {
      const state = scope.run(() => useRunReport(() => first.id))!
      await nextTick()
      await nextTick()
      stream.onerror!({} as Event)
      expect(state.streamState.value).toBe('retrying')
      stream.onopen!({} as Event)
      for (let i = 0; i < 6; i++) await nextTick()
      expect(summary.mock.calls).toEqual([[first.id], [first.id, 1], [first.id]])
      expect(state.run.value?.results).toEqual(final.results)
      expect(state.streamState.value).toBe('closed')
    } finally { scope.stop() }
  })
  it('计时使用真实起始时刻，不回退猜测', () => {
    expect(elapsedLabel('1970-01-01T00:00:00Z', 3723000)).toBe('01:02:03')
    expect(elapsedLabel('无效', Date.now())).toBe('未记录')
  })
})

describe('补测与整份重测确认', () => {
  const plan = { requests: 2, worst_requests: 4, estimated_input_tokens: 10, max_output_tokens: 8192, worst_output_tokens: null, warnings: [] }
  it('确认页优先使用本次试算的主连接和裁判连接，旧预览仍可回退', async () => {
    vi.stubGlobal('crypto', { randomUUID: () => 'test-id' })
    const fixture = run([{ ...pelican(), status: 'error' }])
    fixture.config.judge = { profile_id: 'judge', model: 'judge-model' }
    const profile: Profile = { id: fixture.config.profile_id, name: '本次主连接', protocol: 'responses', base_url: 'https://main.invalid', masked: 'masked' }
    const judge_profile: Profile = { ...profile, id: 'judge', name: '本次裁判', protocol: 'messages', base_url: 'https://judge.invalid' }
    const cached: Profile[] = [profile, judge_profile].map(p => ({ ...p, name: '旧连接', protocol: 'chat', base_url: 'https://old.invalid' }))
    const preview = { ...plan, profile, judge_profile, revision: 'revision' }
    vi.spyOn(api, 'retryPreview').mockResolvedValueOnce({ ...preview, retrying: 1 })
      .mockResolvedValueOnce({ ...plan, revision: 'old', retrying: 1 })
    vi.spyOn(api, 'rerunPreview').mockResolvedValue({ preview, config: fixture.config, revision: 'outer',
      protocol: 'chat', endpoint: 'https://outer.invalid', pack_version: 'mock', fingerprint_version: null })
    for (const kind of ['retry', 'rerun'] as const) {
      const html = await renderReport(fixture, kind, cached)
      for (const label of ['本次主连接 · responses', profile.base_url, '本次裁判 · messages', judge_profile.base_url]) expect(html).toContain(label)
      expect(html).not.toContain('https://old.invalid')
      expect(html).not.toContain('https://outer.invalid')
    }
    const legacy = await renderReport(fixture, 'retry', cached)
    expect(legacy).toContain('旧连接 · chat')
    expect(legacy).toContain('https://old.invalid')
  })
  it('预览不发起执行，网络失败复用标识，409 后禁止再发', async () => {
    vi.stubGlobal('crypto', { randomUUID: () => 'test-id' })
    vi.spyOn(api, 'retryPreview').mockResolvedValue({ ...plan, retrying: 1, revision: 'revision' })
    const submit = vi.spyOn(api, 'retry').mockRejectedValueOnce(new Error('超时')).mockRejectedValueOnce(new ApiError('已过期', 409))
    const preview = await previewLaunch('r', 'retry')
    expect(submit).not.toHaveBeenCalled()
    expect(preview.estimate.worst_output_tokens).toBeNull()
    await expect(preview.submit()).rejects.toThrow('超时')
    await expect(preview.submit()).rejects.toMatchObject({ status: 409 })
    await expect(preview.submit()).rejects.toMatchObject({ status: 409 })
    expect(submit.mock.calls).toEqual([['r', 'revision', 'test-id'], ['r', 'revision', 'test-id']])
  })
  it('整份重测绑定外层修订号，不能拿基础请求代替最坏请求', async () => {
    vi.stubGlobal('crypto', { randomUUID: () => 'total-id' })
    const snapshot = { preview: plan, config: run([]).config, revision: 'outer', protocol: 'chat' as const, endpoint: 'mock', pack_version: 'mock', fingerprint_version: null }
    const preview = vi.spyOn(api, 'rerunPreview').mockResolvedValue(snapshot)
    const submit = vi.spyOn(api, 'rerun').mockResolvedValue({ id: 'new' })
    await (await previewLaunch('r', 'rerun')).submit()
    expect(submit).toHaveBeenCalledWith('r', 'outer', 'total-id')
    for (const worst_requests of [241, 0, undefined]) {
      preview.mockResolvedValueOnce({ ...snapshot, preview: { ...plan, worst_requests } })
      await expect(previewLaunch('r', 'rerun')).rejects.toThrow('预览')
    }
    expect(submit).toHaveBeenCalledTimes(1)
  })
})

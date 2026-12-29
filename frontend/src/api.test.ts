import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { api, clearSession } from './api'
const fetchMock = vi.fn<typeof fetch>()
function response(body: unknown, status = 200) { return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }) }
beforeEach(() => { clearSession(); fetchMock.mockReset(); vi.stubGlobal('fetch', fetchMock) })
afterEach(() => { vi.unstubAllGlobals() })

describe('同源 API 与内存 CSRF', () => {
  it('解锁后所有写操作带 CSRF 与同源 cookie', async () => {
    fetchMock.mockResolvedValueOnce(response({ csrf: 'test-csrf' })).mockResolvedValueOnce(response({ id: 'new' }))
    await api.authenticate('local-passphrase', false)
    await api.addProfile({ name: '测试', key: 'only-in-request', protocol: 'chat', base_url: 'https://api.example.com/v1' })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/vault/unlock')
    const [url, options] = fetchMock.mock.calls[1]!
    expect(url).toBe('/api/profiles')
    expect(options?.credentials).toBe('same-origin')
    expect(options?.headers).toMatchObject({ 'X-CSRF-Token': 'test-csrf' })
    expect(JSON.parse(options?.body as string)).toEqual({ name: '测试', key: 'only-in-request', protocol: 'chat', base_url: 'https://api.example.com/v1' })
  })
  it.each([
    'https://api.example.com/v1',
    'http://localhost:8000',
    'http://127.0.0.1:8000/v1',
    'http://192.168.1.10:8000/v1',
    'http://10.0.0.5:8000/v1',
    'http://172.16.0.5:8000/v1',
    'http://[::1]:8000/v1',
    'http://host.docker.internal:8000/v1',
    'http://model-service:8000/v1',
  ])('保存地址 %s 时仅发送四个契约字段，不探测服务或写浏览器存储', async (base_url) => {
    const setItem = vi.fn()
    vi.stubGlobal('localStorage', { setItem })
    const payload = { name: '独立服务', key: 'only-in-request', protocol: 'chat', base_url }
    const profile = { id: 'new', name: payload.name, masked: '****uest', protocol: payload.protocol, base_url }
    fetchMock.mockResolvedValueOnce(response(profile))
    await expect(api.addProfile(payload)).resolves.toEqual(profile)
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/profiles')
    const options = fetchMock.mock.calls[0]?.[1]
    expect(options).toMatchObject({ method: 'POST', credentials: 'same-origin', cache: 'no-store' })
    expect(JSON.parse(options?.body as string)).toEqual(payload)
    expect(setItem).not.toHaveBeenCalled()
  })
  it('读取密钥列表保留各自的服务地址，不自动获取模型', async () => {
    const profiles = [
      { id: 'https', name: '远程服务', masked: '****1234', protocol: 'chat', base_url: 'https://api.example.com/v1' },
      { id: 'internal', name: '宿主机服务', masked: '****5678', protocol: 'messages', base_url: 'http://host.docker.internal:8000/v1' },
    ]
    fetchMock.mockResolvedValueOnce(response(profiles))
    await expect(api.profiles()).resolves.toEqual(profiles)
    expect(fetchMock).toHaveBeenCalledOnce()
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/profiles')
  })
  it.each(['', 'new-test-secret'])('编辑密钥发送 PUT、CSRF 和可选新密钥 %s', async key => {
    fetchMock.mockResolvedValueOnce(response({ csrf: 'restored' })).mockResolvedValueOnce(response({ id: 'a/b' }))
    await api.session()
    const body = { name: '已编辑', key, base_url: 'https://new.example.com/v1', protocol: 'responses' }
    await api.updateProfile('a/b', body)
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/profiles/a%2Fb')
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({ method: 'PUT', credentials: 'same-origin', headers: { 'X-CSRF-Token': 'restored' } })
    expect(JSON.parse(fetchMock.mock.calls[1]?.[1]?.body as string)).toEqual(body)
  })
  it('刷新从 session 获取 token，DELETE 也携带 token', async () => {
    fetchMock.mockResolvedValueOnce(response({ csrf: 'restored' })).mockResolvedValueOnce(new Response(null, { status: 204 }))
    await api.session(); await api.deleteProfile('a/b')
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/profiles/a%2Fb')
    expect(fetchMock.mock.calls[1]?.[1]).toMatchObject({ method: 'DELETE', headers: { 'X-CSRF-Token': 'restored' } })
  })
  it('读取模型走缓存 GET，重新获取走 POST + CSRF', async () => {
    const cached = { models: [{ id: 'gpt-6.3-astra' }], fetched_at: '2026-12-16T07:30:00Z', cached: true }
    fetchMock.mockResolvedValueOnce(response(cached)).mockResolvedValueOnce(response({ csrf: 'restored' })).mockResolvedValueOnce(response(cached))
    await expect(api.models('a/b')).resolves.toEqual(cached)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/profiles/a%2Fb/models')
    expect(fetchMock.mock.calls[0]?.[1]).toMatchObject({ method: 'GET' })
    await api.session()
    await expect(api.refreshModels('a/b')).resolves.toEqual(cached)
    expect(fetchMock.mock.calls[2]?.[0]).toBe('/api/profiles/a%2Fb/models/refresh')
    expect(fetchMock.mock.calls[2]?.[1]).toMatchObject({ method: 'POST', credentials: 'same-origin', headers: { 'X-CSRF-Token': 'restored' } })
  })
  it('仅提交被修改的设置，且不把更新代理写入浏览器', async () => {
    const setItem = vi.fn()
    vi.stubGlobal('localStorage', { setItem })
    const patch = { update_proxy_mode: 'custom', update_proxy_url: 'http://localhost:7897' } as const
    fetchMock.mockResolvedValueOnce(response({ csrf: 'restored' })).mockResolvedValueOnce(response({ font_size: 14, ...patch }))
    await api.session()
    await expect(api.saveSettings(patch)).resolves.toEqual({ font_size: 14, ...patch })
    const [url, options] = fetchMock.mock.calls[1]!
    expect(url).toBe('/api/settings')
    expect(options).toMatchObject({ method: 'PATCH', credentials: 'same-origin', headers: { 'X-CSRF-Token': 'restored' } })
    expect(JSON.parse(options?.body as string)).toEqual(patch)
    expect(setItem).not.toHaveBeenCalled()
  })
  it('确认头不进入运行配置，提交号由同一次预览复用', async () => {
    fetchMock.mockResolvedValueOnce(response({ id: 'abc' })).mockResolvedValueOnce(response({ id: 'abc' }))
    const config = { profile_id: 'p', models: ['m'], case_ids: ['svg.pelican'], repeats: 1,
      max_output_tokens: 2048, concurrency: 1, context_size: 4096 as const, case_output_limits: { 'svg.pelican': 32768 } }
    await api.createRun(config, 'snapshot', 'request-id')
    await api.retry('abc', 'retry-snapshot', 'retry-id')
    expect(fetchMock.mock.calls[0][1]?.headers).toMatchObject({ 'X-Preview-Revision': 'snapshot', 'X-Request-Id': 'request-id' })
    expect(JSON.parse(fetchMock.mock.calls[0][1]?.body as string)).toEqual(config)
    expect(fetchMock.mock.calls[1][1]?.headers).toMatchObject({ 'X-Preview-Revision': 'retry-snapshot', 'X-Request-Id': 'retry-id' })
  })
  it('详情按需请求，摘要和选择复用相同的筛选条件', async () => {
    fetchMock.mockResolvedValueOnce(response({})).mockResolvedValueOnce(response({})).mockResolvedValueOnce(response({})).mockResolvedValueOnce(response({}))
    const filters = { case_id: 'svg.pelican', outcome: 'truncated' }
    await api.runs(filters); await api.runIds(filters)
    await api.runSummary('run', 8); await api.result('run', 'r/1')
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([
      '/api/runs?limit=25&offset=0&case_id=svg.pelican&outcome=truncated',
      '/api/runs/ids?case_id=svg.pelican&outcome=truncated',
      '/api/runs/run?view=summary&since=8', '/api/runs/run/results/r%2F1',
    ])
  })
  it('离线重判使用预览修订号，不会混入整份重测接口', async () => {
    const preview = { revision: 7, scoring_version: 'rules-v2', eligible: 2, skipped: 1, changed: 1, items: [] }
    const applied = { summary: { eligible: 2, skipped: 1, changed: 1 } }
    fetchMock.mockResolvedValueOnce(response(preview)).mockResolvedValueOnce(response(applied))
    await expect(api.rescorePreview('run-1')).resolves.toEqual(preview)
    await expect(api.rescore('run-1', 7)).resolves.toEqual(applied)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/runs/run-1/rescore-preview')
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/runs/run-1/rescore?view=receipt')
    expect(fetchMock.mock.calls[1]?.[1]?.method).toBe('POST')
    expect(fetchMock.mock.calls[1]?.[1]?.body).toBe(JSON.stringify({ revision: 7 }))
  })
  it('历史列表发送服务端分页筛选，跨页选择使用轻量 ID 接口', async () => {
    const page = { items: [], total: 201, overall_total: 201, live_total: 1, limit: 25, offset: 50 }
    fetchMock.mockResolvedValueOnce(response(page)).mockResolvedValueOnce(response({ ids: ['old-id'], total: 1 }))
    await expect(api.runs({ limit: 25, offset: 50, status: 'completed', query: '  mock-model  ' })).resolves.toEqual(page)
    await expect(api.runIds({ status: 'completed', query: 'mock-model', excludeLive: true })).resolves.toEqual({ ids: ['old-id'], total: 1 })
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/runs?limit=25&offset=50&status=completed&q=mock-model')
    expect(fetchMock.mock.calls[1]?.[0]).toBe('/api/runs/ids?status=completed&q=mock-model&exclude_live=true')
  })
  it('删除题包与历史记录使用分别编码的本地路径', async () => {
    fetchMock.mockResolvedValueOnce(response({ csrf: 'restored' }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
      .mockResolvedValueOnce(new Response(null, { status: 204 }))
    await api.session()
    await api.deletePack('fixture/pack')
    await api.deleteRun('fixture/run')
    expect(fetchMock.mock.calls.slice(1).map(([url, options]) => [url, options?.method])).toEqual([
      ['/api/packs/fixture%2Fpack', 'DELETE'], ['/api/runs/fixture%2Frun', 'DELETE'],
    ])
  })
  it('清理内存会话，不继续发送旧 token', async () => {
    fetchMock.mockResolvedValueOnce(response({ csrf: 'old' })).mockResolvedValueOnce(response({ csrf: 'new' }))
    await api.session(); clearSession(); await api.authenticate('local-passphrase', false)
    expect(fetchMock.mock.calls[1]?.[1]?.headers).toMatchObject({ 'X-CSRF-Token': '' })
  })
  it('未约定响应体的取消与评审允许空成功响应', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 })).mockResolvedValueOnce(new Response(null, { status: 204 }))
    await expect(api.cancel('run')).resolves.toBeNull()
    await expect(api.review('run', 'result', { score: 0, note: '未满足要求' })).resolves.toBeNull()
  })
  it('迟到的旧会话 401 不会清除已经重新解锁的新会话', async () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    fetchMock.mockResolvedValueOnce(response({ csrf: 'old' }))
    await api.authenticate('first', false)
    let complete!: (r: Response) => void
    fetchMock.mockReturnValueOnce(new Promise<Response>(resolve => { complete = resolve }))
    const old = api.profiles()
    fetchMock.mockResolvedValueOnce(response({ csrf: 'fresh' }))
    await api.authenticate('second', false)
    complete(response({ detail: '旧会话' }, 401))
    await expect(old).rejects.toThrow('旧会话')
    expect(dispatchEvent).not.toHaveBeenCalled()
    fetchMock.mockResolvedValueOnce(response({ models: [] }))
    await api.refreshModels('p', 'version')
    expect(fetchMock.mock.calls.at(-1)?.[1]?.headers).toMatchObject({ 'X-CSRF-Token': 'fresh', 'X-Connection-Version': 'version' })
  })
  it('401 会清理页面会话，错误口令不会触发重复锁定', async () => {
    const dispatchEvent = vi.fn()
    vi.stubGlobal('window', { dispatchEvent })
    fetchMock.mockResolvedValueOnce(response({ detail: '会话过期' }, 401)).mockResolvedValueOnce(response({ detail: '口令错误' }, 401))
    await expect(api.profiles()).rejects.toThrow('会话过期')
    expect(dispatchEvent).toHaveBeenCalledOnce()
    await expect(api.authenticate('wrong-passphrase', false)).rejects.toThrow('口令错误')
    expect(dispatchEvent).toHaveBeenCalledOnce()
  })
  it('约定 JSON 的接口拒绝空响应', async () => {
    fetchMock.mockResolvedValueOnce(new Response(null, { status: 200 }))
    await expect(api.catalog()).rejects.toThrow('无效响应')
  })
  it('使用契约中的 detail 错误，而不是吞掉错误', async () => {
    fetchMock.mockResolvedValueOnce(response({ detail: '需要先解锁保险箱' }, 403))
    await expect(api.catalog()).rejects.toThrow('需要先解锁保险箱')
  })
  it('离线导入发送 JSON 原对象，不包裹或上传可执行内容', async () => {
    fetchMock.mockResolvedValueOnce(response({ active: 'v2' }))
    const payload = { version: 'v2', models: { example: [] } }
    await api.importFingerprints(payload)
    expect(fetchMock.mock.calls[0]?.[0]).toBe('/api/fingerprints/import')
    expect(fetchMock.mock.calls[0]?.[1]?.body).toBe(JSON.stringify(payload))
  })
})

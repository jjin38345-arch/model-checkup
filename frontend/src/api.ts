import type { EffortLevels, AppPreferences, AppStatus, CaseEdit, Catalog, DubiasCheck, FingerprintStatus, ModelList, Preview, ProbeResult, Profile, QuestionPack, RerunPreview, RescorePreview, RescoreSummary, RunConfig, RunDetail, RunPage, RunQuery, RuntimeInfo, Schedule, ScheduleCreate, SchedulePatch, SchedulePreview, ScheduleResult, UpdateCheck } from './types'

let csrf = ''
export function clearSession() { csrf = '' }
export class CancelledError extends Error {
  constructor() { super('已取消'); this.name = 'CancelledError' }
}
export class ApiError extends Error {
  constructor(message: string, public status: number) { super(message); this.name = 'ApiError' }
}
async function request<T>(path: string, method = 'GET', body?: unknown, allowEmpty = false, timeout = 60000, signal?: AbortSignal): Promise<T> {
  const headers: Record<string, string> = { Accept: 'application/json' }
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json'
    headers['X-CSRF-Token'] = csrf
  }
  const combined = signal ? AbortSignal.any([AbortSignal.timeout(timeout), signal]) : AbortSignal.timeout(timeout)
  let response: Response
  try {
    response = await fetch(`/api${path}`, {
      method, headers, credentials: 'same-origin', cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body),
      signal: combined,
    })
  } catch (error) {
    if (signal?.aborted) throw new CancelledError()
    if (error instanceof DOMException && (error.name === 'TimeoutError' || error.name === 'AbortError')) {
      throw new Error('请求超时。操作可能已在服务端完成，请刷新记录确认后再重试。')
    }
    throw new Error('无法连接本地服务，请确认程序正在运行并访问当前端口。')
  }
  const data = response.status === 204 ? null : await response.json().catch(() => null)
  if (!response.ok) {
    if (response.status === 401 && !['/vault/setup', '/vault/unlock', '/session'].includes(path)) {
      clearSession()
      window.dispatchEvent(new Event('vault-session-expired'))
    }
    throw new ApiError(typeof data?.detail === 'string' ? data.detail : `请求未完成（HTTP ${response.status}）`, response.status)
  }
  if (data === null && !allowEmpty) throw new Error('本地服务返回了无效响应，请检查服务状态。')
  return data as T
}
const segment = encodeURIComponent
export const api = {
  status: () => request<AppStatus>('/status'),
  session: async () => { const value = await request<{ csrf: string }>('/session'); csrf = value.csrf },
  authenticate: async (password: string, setup: boolean) => {
    const value = await request<{ csrf: string }>(`/vault/${setup ? 'setup' : 'unlock'}`, 'POST', { password })
    csrf = value.csrf
  },
  lock: () => request<void>('/vault/lock', 'POST', {}, true),
  changePassword: (body: { old_password: string; new_password: string }) => request<{ locked: true }>('/vault/change-password', 'POST', body),
  settings: () => request<AppPreferences>('/settings'),
  saveSettings: (body: Partial<AppPreferences>) => request<AppPreferences>('/settings', 'PATCH', body),
  runtime: () => request<RuntimeInfo>('/settings/runtime'),
  backupUrl: () => '/api/backup',
  openDataDir: () => request<void>('/settings/open-data-dir', 'POST', {}, true),
  changePort: (body: { port: number }) => request<{ new_url: string; restarting: boolean }>('/settings/port', 'POST', body),
  quit: () => request<{ quitting: boolean }>('/app/quit', 'POST', {}),
  profiles: () => request<Profile[]>('/profiles'),
  addProfile: (body: { name: string; key: string; protocol: string; base_url: string }) => request<Profile>('/profiles', 'POST', body),
  updateProfile: (id: string, body: { name: string; key?: string; protocol: string; base_url: string }) => request<Profile>(`/profiles/${segment(id)}`, 'PUT', body),
  deleteProfile: (id: string) => request<void>(`/profiles/${segment(id)}`, 'DELETE', undefined, true),
  effortLevels: () => request<EffortLevels>('/effort-levels'),
  models: (id: string) => request<ModelList>(`/profiles/${segment(id)}/models`),
  refreshModels: (id: string) => request<ModelList>(`/profiles/${segment(id)}/models/refresh`, 'POST', {}),
  probeProfile: (id: string, body: { model: string; prompt: string }, signal?: AbortSignal) => request<ProbeResult>(`/profiles/${segment(id)}/probe`, 'POST', body, false, 90000, signal),
  catalog: () => request<Catalog>('/catalog'),
  packs: () => request<QuestionPack[]>('/packs'),
  deletePack: (hash: string) => request<void>(`/packs/${segment(hash)}`, 'DELETE', undefined, true),
  importPack: (body: unknown) => request<QuestionPack>('/packs/import', 'POST', body),
  preview: (body: RunConfig) => request<Preview>('/runs/preview', 'POST', body),
  createRun: (body: RunConfig) => request<{ id: string }>('/runs', 'POST', body),
  rerunPreview: (id: string) => request<RerunPreview>(`/runs/${segment(id)}/rerun-preview`),
  rerun: (id: string, revision: string) => request<{ id: string }>(`/runs/${segment(id)}/rerun`, 'POST', { revision }),
  runs: (params: RunQuery = {}) => {
    const query = new URLSearchParams({ limit: String(params.limit ?? 25), offset: String(params.offset ?? 0) })
    if (params.status) query.set('status', params.status)
    if (params.query?.trim()) query.set('q', params.query.trim())
    return request<RunPage>(`/runs?${query}`)
  },
  runIds: (params: Pick<RunQuery, 'status' | 'query'> & { excludeLive?: boolean } = {}) => {
    const query = new URLSearchParams()
    if (params.status) query.set('status', params.status)
    if (params.query?.trim()) query.set('q', params.query.trim())
    if (params.excludeLive) query.set('exclude_live', 'true')
    const suffix = query.size ? `?${query}` : ''
    return request<{ ids: string[]; total: number }>(`/runs/ids${suffix}`)
  },
  run: (id: string) => request<RunDetail>(`/runs/${segment(id)}`),
  rescorePreview: (id: string) => request<RescorePreview>(`/runs/${segment(id)}/rescore-preview`),
  rescore: (id: string, revision: number) => request<{ run: RunDetail; summary: RescoreSummary }>(`/runs/${segment(id)}/rescore`, 'POST', { revision }),
  deleteRun: (id: string) => request<void>(`/runs/${segment(id)}`, 'DELETE', undefined, true),
  deleteRuns: (ids: string[]) => request<{ deleted: string[]; skipped: string[] }>('/runs/delete', 'POST', { ids }),
  schedules: () => request<Schedule[]>('/schedules'),
  previewScheduleCreate: (body: ScheduleCreate) => request<SchedulePreview>('/schedules/preview', 'POST', body),
  previewScheduleUpdate: (id: string, body: SchedulePatch) => request<SchedulePreview>(`/schedules/${segment(id)}/preview`, 'POST', body),
  createSchedule: (body: ScheduleCreate) => request<Schedule>('/schedules', 'POST', body),
  updateSchedule: (id: string, body: SchedulePatch) => request<Schedule>(`/schedules/${segment(id)}`, 'PATCH', body),
  deleteSchedule: (id: string) => request<void>(`/schedules/${segment(id)}`, 'DELETE', undefined, true),
  scheduleResults: (id: string) => request<ScheduleResult[]>(`/schedules/${segment(id)}/results`),
  cancel: (id: string) => request<void>(`/runs/${segment(id)}/cancel`, 'POST', {}, true),
  retry: (id: string) => request<{ id: string; retrying: number }>(`/runs/${segment(id)}/retry`, 'POST', {}),
  review: (id: string, result: string, body: { score: number; note: string }) => request<void>(`/runs/${segment(id)}/results/${segment(result)}/review`, 'POST', body, true),
  events: (id: string) => new EventSource(`/api/runs/${segment(id)}/events`, { withCredentials: true }),
  exportUrl: (id: string, format: 'json' | 'csv') => `/api/runs/${segment(id)}/export/${format}`,
  fingerprints: () => request<FingerprintStatus>('/fingerprints'),
  checkFingerprints: () => request<UpdateCheck>('/fingerprints/check', 'POST', {}, false, 100000),
  updateFingerprints: (commit: string) => request<FingerprintStatus>('/fingerprints/update', 'POST', { commit }),
  activateFingerprint: (version: string) => request<FingerprintStatus>('/fingerprints/activate', 'POST', { version }),
  deleteFingerprint: (version: string) => request<FingerprintStatus>(`/fingerprints/${segment(version)}`, 'DELETE'),
  importFingerprints: (body: Record<string, unknown>) => request<FingerprintStatus>('/fingerprints/import', 'POST', body),
  caseEditor: (id: string) => request<CaseEdit>(`/cases/${segment(id)}/edit`),
  saveCaseEdit: (id: string, body: { title?: string; prompt: string; expected: unknown }) => request<CaseEdit>(`/cases/${segment(id)}/edit`, 'PUT', body),
  setCaseTimeout: (id: string, minutes: number | null) => request<{ id: string; timeout_seconds: number; default_seconds: number; timeout_edited: boolean }>(`/cases/${segment(id)}/timeout`, 'PUT', { minutes }),
  resetCaseEdit: (id: string) => request<CaseEdit>(`/cases/${segment(id)}/edit`, 'DELETE'),
  dubias: () => request<FingerprintStatus>('/fingerprints/dubias'),
  checkDubias: () => request<DubiasCheck>('/fingerprints/dubias/check', 'POST', {}, false, 100000),
  updateDubias: () => request<FingerprintStatus>('/fingerprints/dubias/update', 'POST', {}, false, 300000),
  activateDubias: (version: string) => request<FingerprintStatus>('/fingerprints/dubias/activate', 'POST', { version }),
  deleteDubias: (version: string) => request<FingerprintStatus>(`/fingerprints/dubias/${segment(version)}`, 'DELETE'),
}

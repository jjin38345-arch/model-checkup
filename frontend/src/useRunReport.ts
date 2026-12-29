import { computed, ref, shallowRef, watch } from 'vue'
import { api, ApiError, newRequestId } from './api'
import type { Preview, RerunPreview, RunDetail, TestResult } from './types'
import { displayStatus, errorMessage, isLive } from './utils'

type StreamState = 'connecting' | 'connected' | 'retrying' | 'closed'
const revision = (n: unknown): n is number => typeof n === 'number' && Number.isSafeInteger(n) && n >= 0
const resultKey = (r: TestResult) => JSON.stringify([r.model, r.case_id, r.repeat ?? 1])

/** 每次试算绑定一次请求标识。网络错误可复用，409 后必须由用户重新试算。 */
export async function previewLaunch(runId: string, kind: 'retry' | 'rerun') {
  let rerun: RerunPreview | undefined
  let retrying = 0
  let estimate: Preview
  let token: string | undefined
  if (kind === 'retry') {
    const response = await api.retryPreview(runId)
    estimate = response
    retrying = response.retrying
    token = estimate.revision
  } else {
    rerun = await api.rerunPreview(runId)
    estimate = rerun.preview
    token = rerun.revision
  }
  const { worst_requests: worst, requests } = estimate
  if (!token || worst == null || !Number.isSafeInteger(worst) || !Number.isSafeInteger(requests)
    || requests < 0 || worst < requests || worst > 240 || (kind === 'retry' && !(retrying > 0))) {
    throw new Error('预览缺少有效修订号或请求额度不符合限制。')
  }
  const revision = token
  const requestId = newRequestId()
  let expired = false
  async function submit() {
    if (expired) throw new ApiError('预览已过期，请重新预览。', 409)
    try {
      return kind === 'retry' ? await api.retry(runId, revision, requestId) : await api.rerun(runId, revision, requestId)
    } catch (e) {
      if (e instanceof ApiError && e.status === 409) expired = true
      throw e
    }
  }
  return { estimate, rerun, retrying, submit }
}

/** 不按 result.id 合并：补测可以替换同一个模型、题目、轮次的旧 id。null 表示需要无 since 的快照。 */
export function mergeRunSummary(current: RunDetail | null, next: RunDetail): RunDetail | null {
  if (current && current.id !== next.id) return null
  if (current && revision(current.revision) && revision(next.revision) && next.revision < current.revision) return null
  if (!next.delta) {
    if (!current || !isLive(current.status)) return next
    // 跳修订和终态快照也只更新变化项，不能让已打开题目反复取回答、重挂沙箱。
    const old = new Map(current.results.map(row => [row.id, row]))
    const results = next.results.map(row => {
      const before = old.get(row.id)
      return before && JSON.stringify(row) === JSON.stringify(before) ? before : row
    })
    return { ...next, results }
  }
  if (!current || !revision(current.revision) || !revision(next.revision) || next.revision > current.revision + 1) return null
  const byKey = new Map(current.results.map(row => [resultKey(row), row]))
  for (const row of next.results) byKey.set(resultKey(row), row)
  const results = [...byKey.values()]
  if (results.length !== next.completed) return null
  return { ...current, ...next, results, delta: false,
    fingerprint_summary: next.fingerprint_summary ?? current.fingerprint_summary }
}

export function elapsedLabel(started: string, now: number) {
  const ms = now - Date.parse(started)
  if (!Number.isFinite(ms)) return '未记录'
  const seconds = Math.max(0, Math.floor(ms / 1000))
  const digits = (v: number) => String(v).padStart(2, '0')
  return `${seconds >= 3600 ? `${digits(Math.floor(seconds / 3600))}:` : ''}${digits(Math.floor(seconds / 60) % 60)}:${digits(seconds % 60)}`
}

/** 详情仅在展开期间可用。关闭、补测替换、切换报告或锁库都使旧请求失效。 */
export function useResultDetail(runId: () => string, result: () => TestResult) {
  const expanded = ref(false)
  const reload = ref(0)
  const detail = shallowRef<TestResult | null>(null)
  const loadError = ref('')
  watch([expanded, result, runId, reload], async ([open, row, id], _, cleanup) => {
    let current = true
    cleanup(() => { current = false; detail.value = null })
    loadError.value = ''
    if (!open) return
    if (row.detail_loaded === true || (row.detail_loaded == null && typeof row.answer === 'string')) {
      detail.value = row
      return
    }
    try {
      const value = await api.result(id, row.id)
      if (!current) return
      if (value.id !== row.id || value.case_id !== row.case_id || value.model !== row.model
        || (value.repeat ?? 1) !== (row.repeat ?? 1) || value.detail_loaded === false || displayStatus(value) !== displayStatus(row)) {
        throw new Error('题目记录已变化，请刷新报告。')
      }
      detail.value = value
    } catch (e) { if (current) loadError.value = errorMessage(e) }
  })
  return { expanded, detail, loadError, retryDetail: () => { reload.value++ } }
}

export function useRunReport(id: () => string) {
  // 大报告不可变替换，未变化题目的引用保持不变，不触发已打开证据的再次加载。
  const run = shallowRef<RunDetail | null>(null)
  const loading = ref(true)
  const error = ref('')
  const phase = ref('')
  const streamState = ref<StreamState>('closed')
  const now = ref(Date.now())
  const live = computed(() => !!run.value && isLive(run.value.status))
  const elapsed = computed(() => {
    const value = run.value
    if (!value) return '未记录'
    const retry = value.retry_history?.at(-1)?.at
    const start = value.status === 'queued' ? retry : value.started_at || retry
    return elapsedLabel(start || value.created_at, now.value)
  })
  watch(live, (active, _, cleanup) => {
    if (!active) return
    now.value = Date.now()
    const timer = setInterval(() => { now.value = Date.now() }, 1000)
    cleanup(() => clearInterval(timer))
  })

  let reload: () => Promise<void> = async () => {}
  watch(id, (runId, _, cleanup) => {
    let stopped = false
    let source: EventSource | null = null
    let fallback: ReturnType<typeof setTimeout> | undefined
    let pending: Promise<void> | undefined
    let queued = false
    let snapshot = false
    let stageUpdate = 0
    run.value = null
    phase.value = error.value = ''
    loading.value = true

    function disconnect() {
      clearTimeout(fallback)
      fallback = undefined
      source?.close()
      source = null
      streamState.value = 'closed'
    }
    function recover() {
      if (stopped || fallback !== undefined || !live.value) return
      // 浏览器通常自动重连；终止型错误或暂时读不到终态时也要能补齐。
      fallback = setTimeout(() => {
        fallback = undefined
        if (source?.readyState === 2) disconnect()
        void sync()
      }, 3500)
    }
    function connect() {
      if (source || stopped || !live.value) return
      streamState.value = 'connecting'
      let stream: EventSource
      try { stream = source = api.events(runId) }
      catch { streamState.value = 'retrying'; recover(); return }
      stream.onopen = () => {
        if (stream !== source) return
        clearTimeout(fallback)
        fallback = undefined
        streamState.value = 'connected'
        void sync() // 覆盖初次快照与订阅间隙，也覆盖重连期间丢失的通知。
      }
      stream.onerror = () => {
        if (stream !== source) return
        streamState.value = 'retrying'
        recover()
      }
      stream.onmessage = event => {
        if (stream !== source) return
        try {
          const data = JSON.parse(event.data) as { type: string; revision?: number; phase?: string }
          if (!['phase', 'update', 'done'].includes(data.type)) return
          const last = run.value?.revision
          if (revision(last) && revision(data.revision) && data.revision < last) return
          if (typeof data.phase === 'string') { phase.value = data.phase; stageUpdate++ }
          if (data.type !== 'done' && revision(last) && data.revision === last) return
          if (data.type === 'phase' && !revision(data.revision)) return
          if (data.type === 'done') disconnect()
          void sync(!revision(data.revision) || !revision(last) || data.revision > last + 1)
        } catch { void sync(true) }
      }
    }
    async function load(full: boolean) {
      const current = run.value
      const stage = stageUpdate
      const since = full ? undefined : current?.revision
      try {
        const response = revision(since) ? await api.runSummary(runId, since) : await api.runSummary(runId)
        if (stopped) return
        let value = mergeRunSummary(current, response)
        if (!value && revision(since)) {
          const fresh = await api.runSummary(runId)
          if (stopped) return
          value = fresh.delta ? null : mergeRunSummary(current, fresh)
        }
        if (!value || value.id !== runId) throw new Error('报告版本不连续，请重新加载摘要。')
        if (stage === stageUpdate && value.phase !== undefined) phase.value = value.phase
        run.value = value
        error.value = ''
        if (!isLive(value.status)) { disconnect(); phase.value = '' }
        else if (!source && !queued) connect()
        else if (streamState.value === 'retrying') recover()
      } catch (e) {
        if (stopped) return
        error.value = errorMessage(e)
        if (e instanceof ApiError && [401, 404].includes(e.status)) {
          disconnect()
          run.value = null
          queued = false
        } else recover()
      } finally { if (!stopped) loading.value = false }
    }
    // 串行合并密集通知；手动刷新/跨修订缺口优先，绝不退回完整回答接口。
    function sync(full = false): Promise<void> {
      if (stopped) return Promise.resolve()
      queued = true
      snapshot ||= full
      if (!pending) {
        pending = (async () => {
          while (queued && !stopped) {
            const fullNext = snapshot
            queued = snapshot = false
            await load(fullNext)
          }
          pending = undefined
        })()
      }
      return pending
    }
    cleanup(() => { stopped = true; disconnect(); run.value = null })
    reload = () => sync(true)
    void reload()
  }, { immediate: true })
  return { run, live, loading, error, phase, elapsed, streamState, refresh: () => reload() }
}

import { onBeforeUnmount, onMounted, reactive } from 'vue'
import { api } from './api'
import type { AppStatus } from './types'
import { errorMessage } from './utils'

export interface ServiceSnapshot {
  checking: boolean
  lastSeen: number | null
  error: string
}

// 不把 200 但缺少状态的响应当作“已连接”或会话失效。
export async function readServiceStatus(signal?: AbortSignal): Promise<AppStatus> {
  const data = await api.status(signal)
  if (!data || typeof data.configured !== 'boolean' || typeof data.unlocked !== 'boolean' ||
      typeof data.version !== 'string' || !data.version.trim() || (data.unlocked && !data.configured)) {
    throw new Error('本地服务返回的状态不完整，请检查程序版本和端口。')
  }
  return data
}

// 从上一次请求结束算起；后台标签不轮询，回到前台立即追平。
export function useVisibleRefresh(refresh: () => Promise<void>, interval: () => number) {
  let timer: ReturnType<typeof setTimeout> | undefined
  let active = false
  let busy = false
  let generation = 0
  function schedule() {
    clearTimeout(timer)
    if (active && !document.hidden) timer = setTimeout(tick, interval())
  }
  async function tick() {
    if (!active || busy || document.hidden) return
    const own = generation
    clearTimeout(timer)
    busy = true
    try { await refresh() }
    finally {
      if (own === generation) { busy = false; schedule() }
    }
  }
  function visibilityChanged() {
    if (document.hidden) clearTimeout(timer)
    else void tick()
  }
  function stop() {
    generation++
    active = busy = false
    clearTimeout(timer)
  }
  function start() {
    active = true
    schedule()
  }
  onMounted(() => document.addEventListener('visibilitychange', visibilityChanged))
  onBeforeUnmount(() => {
    stop()
    document.removeEventListener('visibilitychange', visibilityChanged)
  })
  return { start, stop, tick }
}

// 只读本机 /status；断网不等于会话过期，也不代表上游模型不可用。
export function useService(onStatus: (status: AppStatus) => void) {
  const service = reactive<ServiceSnapshot>({ checking: false, lastSeen: null, error: '' })
  let generation = 0
  let pending: AbortController | undefined
  function record() {
    service.error = ''
    service.lastSeen = Date.now()
  }
  async function check() {
    const own = generation
    pending = new AbortController()
    service.checking = true
    try {
      const current = await readServiceStatus(pending.signal)
      if (own !== generation) return
      record()
      onStatus(current)
    } catch (e) {
      if (own === generation) service.error = errorMessage(e)
    } finally {
      if (own === generation) { pending = undefined; service.checking = false }
    }
  }
  const polling = useVisibleRefresh(check, () => service.error ? 8_000 : 20_000)
  function start() {
    record() // 仅在状态或解锁请求成功后启动。
    polling.start()
  }
  function stop() {
    generation++
    pending?.abort()
    pending = undefined
    polling.stop()
    service.checking = false
    service.lastSeen = null
    service.error = ''
  }
  onBeforeUnmount(stop)
  return { service, start, stop, check: polling.tick }
}

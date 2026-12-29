<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import {
  Activity, ArrowRight, CalendarClock, Check, ChevronRight, CircleAlert, Clock3, Fingerprint, FlaskConical,
  History, KeyRound, LoaderCircle, Plus, RefreshCw, Server,
} from 'lucide-vue-next'
import type { Catalog, FingerprintEngineId, FingerprintStatus, Profile, RunStatus, RunSummary, Schedule } from '../types'
import { api } from '../api'
import { errorMessage } from '../utils'
import { useVisibleRefresh, type ServiceSnapshot } from '../useService'
import PulseDial from './ui/PulseDial.vue'

const props = defineProps<{
  profiles: Profile[]
  catalog: Catalog | null
  version: string
  service: ServiceSnapshot
  workspaceLoading?: boolean
  profilesUnavailable?: boolean
}>()
const emit = defineEmits<{
  start: []; profiles: []; add: []; fingerprints: []; schedules: []; history: []; openRun: [id: string]; refresh: []
}>()
const runs = ref<RunSummary[]>([])
const runsTotal = ref(0)
const schedules = ref<Schedule[]>([])
const fingerprintStatus = ref<FingerprintStatus | null>(null)
const dubiasStatus = ref<FingerprintStatus | null>(null)
const loading = ref(true)
const runsError = ref('')
const schedulesError = ref('')
const fingerprintError = ref('')
const liveRun = ref<RunSummary | null>(null)
const lastUpdate = ref<number | null>(null)
const firstLoad = computed(() => lastUpdate.value === null && !runsError.value)
const stale = computed(() => !!runsError.value || !!props.service.error)
const serviceLabel = computed(() => props.service.error ? '暂不可用' : props.service.lastSeen ? '已连接' : '正在检查')
const clock = new Intl.DateTimeFormat('zh-CN', { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false })
const statusLabels: Record<RunStatus, string> = { queued: '排队中', running: '进行中', completed: '已完成', cancelled: '已取消', interrupted: '已中断', failed: '失败' }
const dateFormat = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
const recentRuns = computed(() => runs.value.slice().sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0)).slice(0, 5))
const pendingSchedules = computed(() => schedules.value.filter(plan => plan.needs_confirmation && !plan.deleted_at))
const enabledSchedules = computed(() => schedules.value.filter(plan => plan.enabled && !plan.needs_confirmation && !plan.deleted_at))
const nextSchedule = computed(() => enabledSchedules.value
  .filter(plan => Number.isFinite(Date.parse(plan.next_run_at || '')))
  .sort((a, b) => Date.parse(a.next_run_at!) - Date.parse(b.next_run_at!))[0])
const probeFailures = computed(() => props.profiles.filter(p => p.last_probe?.ok === false))
const attentionRuns = computed(() => recentRuns.value.map(run => {
  const counts = run.result_counts || {}
  const notes: string[] = []
  if (counts.truncated) notes.push(`${counts.truncated} 项截断`)
  if (counts.error) notes.push(`${counts.error} 项请求错误`)
  if (counts.review) notes.push(`${counts.review} 项待评审`)
  if (run.status === 'interrupted') notes.push('已中断')
  if (run.status === 'failed') notes.push('运行失败')
  return { run, note: notes.join(' · ') }
}).filter(item => item.note))
const needsAttention = computed(() => attentionRuns.value.length || pendingSchedules.value.length || probeFailures.value.length)

const selectedEngine = ref<FingerprintEngineId>()
const activeDubias = computed(() => dubiasStatus.value?.versions.find(version => version.id === dubiasStatus.value?.active) || null)
const activeModeltrace = computed(() => fingerprintStatus.value?.versions.find(version => version.id === fingerprintStatus.value?.active) || null)
const fingerprintCard = computed(() => {
  if (loading.value && !fingerprintStatus.value && !dubiasStatus.value) return { label: '加载中', detail: '正在读取版本' }
  if (!selectedEngine.value) return { label: '暂不可用', detail: fingerprintError.value || '未能读取当前指纹引擎' }
  const parts = [
    { id: 'dubias', name: 'Dubias', source: dubiasStatus.value, version: activeDubias.value },
    { id: 'modeltrace', name: 'ModelTrace', source: fingerprintStatus.value, version: activeModeltrace.value },
  ].filter(part => selectedEngine.value === 'both' || part.id === selectedEngine.value)
  return {
    label: parts.map(part => {
      const value = part.source ? fingerprintLabel(part.version?.id) : '暂不可用'
      return parts.length > 1 ? `${part.name} · ${value}` : value
    }).join(' / '),
    detail: parts.map(part => part.source
      ? `${part.name} · ${part.version?.models ?? '—'} 个模型`
      : parts.length > 1 ? `${part.name} · 读取失败` : fingerprintError.value || '打开指纹库查看详情'
    ).join(' / '),
  }
})
function fingerprintLabel(value: string | undefined) { if (!value) return '未提供'; return '版本 ' + value.replace(/^db-/i, '').slice(0, 8) }
function formatDate(value: string | null | undefined) { if (!value) return '暂未安排'; const date = new Date(value); return Number.isNaN(date.getTime()) ? '时间不可用' : dateFormat.format(date) }
function progress(run: RunSummary) {
  const { completed, total } = run.retry_progress ?? run
  return total > 0 ? Math.min(100, Math.max(0, completed * 100 / total)) : 0
}
function progressLabel(run: RunSummary) {
  const { completed, total } = run.retry_progress ?? run
  return `${run.retry_progress ? '本轮补测 ' : ''}${completed} / ${total} 项`
}
function modelSummary(models: string[]) { if (!models.length) return '未记录模型'; const first = models.slice(0, 2).join('、'); return models.length > 2 ? first + ' 等 ' + models.length + ' 个模型' : first }

let generation = 0
let mounted = false
function current(own: number) { return mounted && own === generation }
async function readRuns(own: number) {
  try {
    const page = await api.runs({ limit: 5 })
    if (!current(own)) return
    const running = page.items.find(run => run.status === 'running')
    const queued = page.items.find(run => run.status === 'queued')
    let live = running || queued
    // 补测保留旧记录的创建时间，未必排在最近五条里。只额外查有缺口的在途摘要。
    const here = page.items.filter(run => run.status === 'running' || run.status === 'queued').length
    if (!running && here < page.live_total) {
      const active = await api.runs({ limit: 1, status: 'running' })
      if (!current(own)) return
      live = active.items[0] || queued
      if (!live && active.live_total) {
        const waiting = await api.runs({ limit: 1, status: 'queued' })
        if (!current(own)) return
        live = waiting.items[0]
      }
    }
    // 同批数据一次更新，补查期间保持旧主操作，避免“继续查看”闪变成“新建测试”。
    liveRun.value = live || null
    runs.value = page.items
    runsTotal.value = page.overall_total
    lastUpdate.value = Date.now()
    runsError.value = ''
  } catch (e) { if (current(own)) runsError.value = errorMessage(e) }
}
async function readSchedules(own: number) {
  try {
    const next = await api.schedules()
    if (!current(own)) return
    schedules.value = next
    schedulesError.value = ''
  } catch (e) { if (current(own)) schedulesError.value = errorMessage(e) }
}
async function readFingerprints(own: number) {
  const [modeltrace, dubias] = await Promise.allSettled([api.fingerprints(), api.dubias()])
  if (!current(own)) return
  fingerprintStatus.value = modeltrace.status === 'fulfilled' ? modeltrace.value : null
  dubiasStatus.value = dubias.status === 'fulfilled' ? dubias.value : null
  if (fingerprintStatus.value) selectedEngine.value = fingerprintStatus.value.selected_engine
  fingerprintError.value = modeltrace.status === 'rejected' ? errorMessage(modeltrace.reason)
    : dubias.status === 'rejected' && selectedEngine.value !== 'modeltrace' ? errorMessage(dubias.reason) : ''
}
// 概览只查分页摘要；不订阅整份报告，不轮询指纹库或触发上游探活。
// 在途进度独立刷新，指纹库或定时计划读取较慢时也不会阻塞。
const progressPolling = useVisibleRefresh(async () => {
  if (!props.service.error) await readRuns(generation)
}, () => liveRun.value ? 4_000 : 30_000)
const schedulePolling = useVisibleRefresh(async () => {
  if (!props.service.error) await readSchedules(generation)
}, () => 30_000)
async function refresh() {
  const own = ++generation
  progressPolling.stop()
  schedulePolling.stop()
  loading.value = true
  await Promise.all([
    readRuns(own).then(() => { if (current(own)) progressPolling.start() }),
    readSchedules(own).then(() => { if (current(own)) schedulePolling.start() }),
    readFingerprints(own),
  ])
  if (!current(own)) return
  loading.value = false
}
function refreshAll() { emit('refresh'); if (!props.service.error) void refresh() }
watch(() => props.service.error, (error, previous) => { if (!error && previous && !loading.value) void refresh() })
onMounted(() => { mounted = true; void refresh() })
onBeforeUnmount(() => { mounted = false; generation++ })
</script>

<template>
  <section class="dashboard" aria-labelledby="dashboard-title">
    <header class="page-heading dashboard-heading">
      <h1 id="dashboard-title">概览</h1>
      <div class="button-row">
        <span v-if="lastUpdate" class="update-time small muted">{{ stale ? '上次同步' : '更新于' }} {{ clock.format(lastUpdate) }}</span>
        <button class="button refresh-button" :disabled="loading || workspaceLoading || service.checking" :aria-busy="loading || workspaceLoading" aria-label="刷新概览数据" @click="refreshAll">
          <RefreshCw :size="16" :class="{ spin: loading }" />刷新
        </button>
      </div>
    </header>
    <div class="dashboard-board">
      <section class="dashboard-hero" aria-labelledby="hero-title">
        <div class="hero-copy">
          <template v-if="liveRun">
            <span class="hero-kicker"><Activity :size="17" />{{ stale ? '上次同步' : '当前任务' }} · {{ statusLabels[liveRun.status] }}</span>
            <h2 id="hero-title">{{ liveRun.retry_progress ? '' : liveRun.status === 'queued' ? '等待执行 ' : '已返回 ' }}{{ progressLabel(liveRun) }}</h2>
            <p class="live-models">
              <template v-if="liveRun.retry_progress">整份报告已返回 {{ liveRun.completed }} / {{ liveRun.total }} 项 · </template>
              {{ liveRun.profile_name || '本地连接' }} · {{ modelSummary(liveRun.models) }}
            </p>
            <button class="button primary hero-primary" @click="emit('openRun', liveRun.id)">继续查看<ArrowRight :size="17" /></button>
          </template>
          <template v-else-if="firstLoad || workspaceLoading">
            <h2 id="hero-title" role="status"><LoaderCircle class="spin" :size="23" /> 正在读取工作台…</h2>
          </template>
          <template v-else-if="profilesUnavailable || stale">
            <span class="hero-kicker"><CircleAlert :size="17" />更新未完成</span>
            <h2 id="hero-title">暂时无法确认工作台状态</h2>
            <p>请检查本机服务，重新读取连接和测试进度。</p>
            <button class="button hero-primary" :disabled="loading || service.checking" @click="refreshAll">重新读取<RefreshCw :size="17" /></button>
          </template>
          <template v-else-if="!profiles.length">
            <span class="hero-kicker"><KeyRound :size="17" />准备工作</span>
            <h2 id="hero-title">添加第一个连接</h2>
            <p>准备好 API 地址和密钥。保存连接后，再选模型、题目并预览请求预算。</p>
            <button class="button primary hero-primary" @click="emit('add')"><Plus :size="18" />添加连接</button>
          </template>
          <template v-else>
            <span class="hero-kicker"><FlaskConical :size="17" />{{ profiles.length }} 个连接<template v-if="catalog"> · {{ catalog.cases.length }} 道可选题目</template></span>
            <h2 id="hero-title">开始一次模型检测</h2>
            <p class="hero-intro">预览请求次数和输出上限，确认后开测。</p>
            <button class="button primary hero-primary" @click="emit('start')">新建测试<ArrowRight :size="17" /></button>
          </template>
        </div>
        <div class="hero-dial"><PulseDial :progress="liveRun ? progress(liveRun) : undefined" /></div>
      </section>

      <section class="panel dashboard-panel service-panel" aria-labelledby="service-title">
        <header class="dashboard-panel-heading">
          <h2 id="service-title"><Server :size="18" />本地服务</h2>
          <span class="badge" :class="service.error ? 'error' : service.lastSeen ? 'success' : 'neutral'" role="status">
            <span v-if="service.lastSeen && !service.error" class="status-dot" />{{ serviceLabel }}
          </span>
        </header>
        <p class="service-details">v{{ version }}<template v-if="service.lastSeen"> · 最近响应 {{ clock.format(service.lastSeen) }}</template></p>
        <button class="dashboard-stat" @click="emit('profiles')">
          <span class="stat-icon"><KeyRound :size="19" /></span>
          <span class="stat-body"><strong>连接管理</strong><span>{{ profilesUnavailable ? '连接读取失败' : workspaceLoading ? '正在读取…' : profiles.length ? '已配置 ' + profiles.length + ' 个连接' : '还没有配置连接' }}</span></span>
          <ChevronRight class="stat-arrow" :size="16" />
        </button>
        <button class="dashboard-stat" @click="emit('fingerprints')">
          <span class="stat-icon"><Fingerprint :size="20" /></span>
          <span class="stat-body"><strong>当前指纹库</strong><span>{{ fingerprintCard.detail }}</span><span class="stat-version">{{ fingerprintCard.label }}</span></span>
          <ChevronRight class="stat-arrow" :size="16" />
        </button>
        <p v-if="fingerprintError && fingerprintCard.detail !== fingerprintError" role="alert" class="dashboard-feedback">{{ fingerprintError }}</p>
      </section>

      <section class="panel dashboard-panel recent-panel" aria-labelledby="recent-title">
        <header class="dashboard-panel-heading">
          <h2 id="recent-title"><History :size="19" />最近测试<span v-if="lastUpdate" class="count">{{ runsTotal }}</span></h2>
          <button class="text-button" @click="emit('history')">全部记录<ArrowRight :size="15" /></button>
        </header>
        <div v-if="runsError" class="dashboard-feedback" role="alert">
          <CircleAlert :size="16" /><span>{{ runsError }}<template v-if="recentRuns.length"> 以下为上次同步的记录。</template></span>
          <button class="text-button" :disabled="loading" @click="refreshAll">重试</button>
        </div>
        <div v-if="recentRuns.length" class="run-list">
          <button v-for="run in recentRuns" :key="run.id" class="run-row" @click="emit('openRun', run.id)">
            <span class="run-mark" :class="run.status">
              <Activity v-if="run.status === 'running'" :size="18" />
              <Check v-else-if="run.status === 'completed'" :size="18" />
              <CircleAlert v-else-if="run.status === 'failed' || run.status === 'interrupted'" :size="18" />
              <Clock3 v-else :size="18" />
            </span>
            <span class="run-main">
              <strong :title="modelSummary(run.models)">{{ modelSummary(run.models) }}</strong>
              <span class="run-meta">
                <span>{{ run.profile_name || '本地连接' }}</span><span>{{ formatDate(run.created_at) }}</span>
                <span v-if="run.retry_progress">整份报告已返回 {{ run.completed }} / {{ run.total }} 项</span>
              </span>
            </span>
            <span class="run-progress">
              <span class="run-progress-label"><span class="badge" :class="run.status">{{ statusLabels[run.status] }}</span><span>{{ progressLabel(run) }}</span></span>
              <span v-if="run.status === 'running' || run.status === 'queued'" class="progress-track" aria-hidden="true"><span :style="{ width: progress(run) + '%' }" /></span>
            </span>
            <ChevronRight :size="17" class="run-arrow" />
          </button>
        </div>
        <div v-else-if="firstLoad" class="dashboard-empty" role="status"><LoaderCircle :size="19" class="spin" />正在读取近期记录…</div>
        <div v-else-if="!runsError" class="dashboard-empty">
          <span class="empty-icon"><History :size="24" /></span><strong>还没有测试记录</strong>
          <span>开始测试后，可以在这里跟踪进度、打开报告。</span>
        </div>
      </section>

      <aside class="dashboard-side">
        <section class="panel dashboard-panel" aria-labelledby="attention-title">
          <header class="dashboard-panel-heading"><h2 id="attention-title"><CircleAlert :size="18" />待处理</h2><span class="small muted">计划与近期结果</span></header>
          <div v-if="needsAttention" class="attention-list">
            <button v-if="pendingSchedules.length" class="action-row" @click="emit('schedules')">
              <span><strong>{{ pendingSchedules.length }} 个计划待重新确认</strong><small>确认前不会执行</small></span><ChevronRight :size="16" />
            </button>
            <button v-if="probeFailures.length" class="action-row" @click="emit('profiles')">
              <span><strong>{{ probeFailures.length }} 个连接最近探活失败</strong><small>{{ probeFailures[0].name }}</small></span><ChevronRight :size="16" />
            </button>
            <button v-for="{ run, note } in attentionRuns" :key="run.id" class="action-row" @click="emit('openRun', run.id)">
              <span><strong>{{ note }}</strong><small>{{ formatDate(run.created_at) }} · {{ modelSummary(run.models) }}</small></span><ChevronRight :size="16" />
            </button>
          </div>
          <p v-if="stale || schedulesError || profilesUnavailable" class="muted small">部分数据未同步，待处理项可能不完整。</p>
          <p v-else-if="!needsAttention && (loading || workspaceLoading)" class="muted small">正在检查…</p>
          <p v-else-if="!needsAttention" class="nothing-pending"><Check :size="17" />近期暂无待处理项</p>
        </section>
        <section class="panel dashboard-panel" aria-labelledby="next-title">
          <header class="dashboard-panel-heading">
            <h2 id="next-title"><CalendarClock :size="18" />定时测试</h2>
            <button class="text-button" aria-label="管理定时计划" @click="emit('schedules')">管理计划<ArrowRight :size="15" /></button>
          </header>
          <div v-if="schedulesError" class="dashboard-side-body" role="alert">
            <p class="dashboard-feedback">计划数据暂不可用 · {{ schedulesError }}</p>
            <button class="text-button" :disabled="loading" @click="refreshAll">重试读取</button>
          </div>
          <div v-else-if="nextSchedule" class="dashboard-side-body">
            <span>下次执行 · {{ nextSchedule.name }}</span><strong class="next-time">{{ formatDate(nextSchedule.next_run_at) }}</strong>
          </div>
          <p v-else class="muted small">{{ loading ? '正在读取计划…' : enabledSchedules.length ? '暂无下次执行时间' : '暂无启用计划' }}</p>
        </section>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.dashboard { container: dashboard / inline-size; min-width: 0; }
.dashboard-heading { align-items: center; gap: 12px; }
.update-time { margin-right: 8px; font-variant-numeric: tabular-nums; color: var(--muted-on-tint); }
.dashboard-board {
  display: grid; grid-template-columns: minmax(0, 1.85fr) minmax(310px, 1fr); gap: var(--content-gap);
  animation: page-reveal .38s var(--ease-out);
}
.dashboard-hero {
  position: relative; isolation: isolate; overflow: hidden; min-width: 0; min-height: 290px;
  display: grid; grid-template-columns: minmax(0, 1fr) 32%; gap: 4%; align-items: center;
  padding: clamp(26px, 3.4cqi, 50px); border-radius: calc(var(--radius) + 5px);
  border: 1px solid color-mix(in srgb, var(--primary) 18%, var(--border));
  background: radial-gradient(ellipse at 90% 55%, color-mix(in srgb, var(--primary) 20%, transparent), transparent 53%),
    linear-gradient(115deg, var(--surface) 7%, var(--primary-soft) 100%);
  box-shadow: 0 14px 30px -16px color-mix(in srgb, var(--primary) 35%, transparent), inset 0 1px color-mix(in srgb, var(--surface) 76%, transparent);
}
.dashboard-hero::before {
  content: ''; position: absolute; pointer-events: none; inset: -35%; z-index: -1; opacity: 0;
  background: linear-gradient(112deg, transparent 40%, color-mix(in srgb, var(--surface) 63%, transparent) 50%, transparent 60%);
  animation: hero-sheen 7.5s ease-in-out infinite;
}
@keyframes hero-sheen { 0%, 35% { transform: translateX(-56%); opacity: 0; } 52% { opacity: .8; } 77%, 100% { transform: translateX(55%); opacity: 0; } }
.hero-dial { width: 100%; max-width: 242px; justify-self: center; transition: transform .5s var(--ease-out); }
.hero-copy { min-width: 0; }
.hero-kicker { display: inline-flex; align-items: center; gap: 7px; font-size: calc(12px * var(--font-scale)); color: var(--primary-text); font-weight: 600; margin-bottom: 15px; }
.hero-copy h2 { font-size: clamp(21px, calc(2.18cqi * var(--font-scale)), calc(29px * var(--font-scale))); line-height: 1.38; font-weight: 700; letter-spacing: -.02em; text-wrap: balance; }
.hero-copy p { margin-top: 10px; color: var(--muted-on-tint); line-height: 1.8; font-size: calc(12.5px * var(--font-scale)); overflow-wrap: anywhere; }
.hero-intro { text-wrap: balance; }
.live-models { display: -webkit-box; overflow: hidden; -webkit-line-clamp: 3; -webkit-box-orient: vertical; }
.hero-primary { margin-top: 25px; min-height: 46px; gap: 14px; padding-inline: 22px; }
.hero-primary svg { transition: transform .22s var(--ease-out); }
.dashboard-panel { padding: var(--panel-pad); overflow-wrap: anywhere; }
.dashboard-panel-heading, .dashboard-panel-heading h2 { display: flex; align-items: center; gap: 9px; flex-wrap: wrap; }
.dashboard-panel-heading { justify-content: space-between; min-height: 32px; }
.dashboard-panel-heading h2 > svg { color: var(--primary-text); }
.service-panel { display: flex; flex-direction: column; }
.service-details { margin: 3px 0 13px; font-size: calc(11px * var(--font-scale)); color: var(--muted); font-variant-numeric: tabular-nums; }
.dashboard-stat, .action-row, .run-row {
  width: 100%; padding: 11px 0; display: flex; gap: 12px; align-items: center; border: 0; text-align: left; color: var(--text); background: transparent;
  border-radius: var(--radius-sm); transition: transform .26s var(--ease-out), background-color .2s, box-shadow .22s;
}
.dashboard-stat { flex: 1; padding: 11px 12px; background: var(--surface-subtle); }
.dashboard-stat + .dashboard-stat { margin-top: 10px; }
.stat-icon, .run-mark { display: grid; place-items: center; flex: 0 0 36px; height: 36px; border-radius: var(--radius-sm); color: var(--primary-text); background: var(--surface); transition: transform .32s cubic-bezier(.2,.8,.25,1.15), box-shadow .22s; }
.stat-body, .run-main, .action-row > span { display: grid; flex: 1; min-width: 0; gap: 2px; }
.stat-body > strong, .action-row strong { font-size: calc(12.5px * var(--font-scale)); }
.stat-body > span, .action-row small { font-size: calc(11px * var(--font-scale)); color: var(--muted); }
.stat-version { font-variant-numeric: tabular-nums; }
.run-arrow, .stat-arrow, .action-row > svg { color: var(--muted); transition: color .18s, transform .22s var(--ease-out); }
.dashboard-feedback { color: var(--danger); display: flex; align-items: baseline; gap: 9px; font-size: calc(12px * var(--font-scale)); margin-top: 12px; }
.dashboard-feedback > span { flex: 1; min-width: 0; }
.recent-panel { align-self: start; padding-bottom: 10px; }
.run-list { margin: 12px -8px 0; }
.run-row { padding: 15px 8px; position: relative; }
.run-row + .run-row::before, .action-row + .action-row::before { content: ''; position: absolute; top: 0; left: 8px; right: 8px; height: 1px; background: var(--border); }
.run-mark { color: var(--muted); background: var(--surface-subtle); }
.run-mark.completed { color: var(--success); background: var(--success-soft); }
.run-mark.running, .run-mark.queued { color: var(--warning); background: var(--warning-soft); }
.run-mark.failed, .run-mark.interrupted { color: var(--danger); background: var(--danger-soft); }
.run-main > strong, .run-meta > span:first-child, .action-row small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.run-main > strong { font-size: calc(13px * var(--font-scale)); }
.run-meta, .run-progress-label { display: flex; gap: 2px 12px; align-items: center; color: var(--muted); font-size: calc(11px * var(--font-scale)); font-variant-numeric: tabular-nums; }
.run-meta { flex-wrap: wrap; }
.run-progress { display: grid; gap: 7px; max-width: 100%; }
.run-progress-label { flex-wrap: wrap; justify-content: space-between; }
.progress-track { height: 5px; margin: 0; }
.dashboard-empty { min-height: 205px; display: flex; flex-direction: column; align-items: center; justify-content: center; padding-block: 24px; gap: 9px; color: var(--muted); font-size: calc(12px * var(--font-scale)); text-align: center; }
.dashboard-empty strong { color: var(--text); font-size: calc(14px * var(--font-scale)); }
.dashboard-side { display: grid; gap: var(--content-gap); align-content: start; min-width: 0; grid-template-columns: minmax(0, 1fr); }
.dashboard-side .dashboard-panel-heading { margin-bottom: 12px; }
.attention-list { margin: 0 -8px; }
.action-row { position: relative; padding-inline: 8px; }
.action-row strong { color: var(--warning); }
.nothing-pending { display: flex; align-items: center; gap: 7px; font-size: calc(12px * var(--font-scale)); color: var(--success); }
.dashboard-side-body { font-size: calc(12px * var(--font-scale)); color: var(--muted); }
.next-time { display: block; margin-top: 5px; font-size: calc(21px * var(--font-scale)); color: var(--text); font-variant-numeric: tabular-nums; }
@media (hover: hover) {
  .dashboard-hero:hover .hero-dial { transform: scale(1.05); }
  .hero-primary:hover svg { transform: translateX(3px); }
  .dashboard-stat:hover { transform: translateY(-4px); background: var(--primary-soft); box-shadow: var(--shadow-lift); }
  .dashboard-stat:hover .stat-icon { transform: rotate(-14deg) scale(1.14); box-shadow: var(--shadow-card); }
  .run-row:hover, .action-row:hover { background: var(--surface-subtle); }
  .run-row:hover .run-mark { transform: rotate(-10deg) scale(1.08); }
  .run-row:hover .run-arrow, .dashboard-stat:hover .stat-arrow, .action-row:hover > svg { color: var(--primary-text); transform: translateX(3px); }
}
.dashboard-stat:active, .run-row:active, .action-row:active { transform: scale(.985); }
@container dashboard (max-width: 860px) {
  .dashboard-board { grid-template-columns: minmax(0, 1fr); }
  .dashboard-hero { min-height: 238px; }
  .hero-dial { max-width: 190px; }
  .hero-copy h2 { font-size: calc(22px * var(--font-scale)); }
  .service-panel, .dashboard-side { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .service-panel { column-gap: 12px; }
  .service-panel > :not(button) { grid-column: 1 / -1; }
  .dashboard-stat + .dashboard-stat { margin-top: 0; }
  .dashboard-side { align-items: start; }
}
@container dashboard (max-width: 610px) {
  .service-panel, .dashboard-side { grid-template-columns: minmax(0, 1fr); }
  .dashboard-stat + .dashboard-stat { margin-top: 10px; }
  .dashboard-hero { min-height: 0; padding: 22px; }
  .hero-kicker { font-size: calc(11px * var(--font-scale)); margin-bottom: 12px; }
  .update-time { display: none; }
  .run-row { display: grid; grid-template-columns: 32px minmax(0, 1fr) 16px; gap: 9px; }
  .run-mark { width: 32px; height: 32px; }
  .run-progress { grid-column: 2; }
  .run-arrow { grid-column: 3; grid-row: 1 / 3; }
  .dashboard-panel-heading h2 { font-size: calc(14px * var(--font-scale)); }
}
@container dashboard (max-width: 480px) {
  .dashboard-hero { grid-template-columns: minmax(0, 1fr); padding: 19px; }
  .hero-copy h2 { font-size: calc(19px * var(--font-scale)); }
  .hero-copy:has([role="status"]) { padding-right: 50px; }
  .hero-kicker { min-height: 38px; padding-right: 60px; }
  .hero-dial { position: absolute; top: 11px; right: 13px; width: 54px; }
  .hero-primary { margin-top: 18px; }
  .run-meta { flex-direction: column; align-items: stretch; }
  .dashboard-panel-heading { gap: 4px 8px; }
}
</style>

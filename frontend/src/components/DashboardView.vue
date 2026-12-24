<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, ArrowRight, CalendarClock, CircleAlert, Clock3, Fingerprint, FlaskConical, KeyRound, LoaderCircle, RefreshCw } from 'lucide-vue-next'
import type { Catalog, FingerprintEngineId, FingerprintStatus, Profile, RunStatus, RunSummary, Schedule } from '../types'
import { api } from '../api'
import { errorMessage } from '../utils'

const props = defineProps<{ profiles: Profile[]; catalog: Catalog | null; version: string }>()
const emit = defineEmits<{ start: []; profiles: []; fingerprints: []; schedules: []; openRun: [id: string] }>()
const runs = ref<RunSummary[]>([])
const runsTotal = ref(0)
const schedules = ref<Schedule[]>([])
const fingerprintStatus = ref<FingerprintStatus | null>(null)
const dubiasStatus = ref<FingerprintStatus | null>(null)
const loading = ref(true)
const runsError = ref('')
const schedulesError = ref('')
const fingerprintError = ref('')
let generation = 0
let mounted = false
const statusLabels: Record<RunStatus, string> = { queued: '排队中', running: '进行中', completed: '已完成', cancelled: '已取消', interrupted: '已中断', failed: '失败' }
const dateFormat = new Intl.DateTimeFormat('zh-CN', { month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' })
const recentRuns = computed(() => runs.value.slice().sort((a, b) => (Date.parse(b.created_at) || 0) - (Date.parse(a.created_at) || 0)).slice(0, 5))
const enabledSchedules = computed(() => schedules.value.filter(schedule => schedule.enabled))
const nextSchedule = computed(() => enabledSchedules.value.filter(schedule => schedule.next_run_at).slice().sort((a, b) => (Date.parse(a.next_run_at || '') || 0) - (Date.parse(b.next_run_at || '') || 0))[0] || null)
const engineChoice = ref<FingerprintEngineId>('dubias')
const selectedEngine = computed<FingerprintEngineId>(() => fingerprintStatus.value?.selected_engine || engineChoice.value)
const activeDubias = computed(() => dubiasStatus.value?.versions.find(version => version.id === dubiasStatus.value?.active) || null)
const activeModeltrace = computed(() => fingerprintStatus.value?.versions.find(version => version.id === fingerprintStatus.value?.active) || null)
const fingerprintsAvailable = computed(() => fingerprintStatus.value !== null)
const fingerprintCard = computed(() => {
  if (loading.value && !fingerprintStatus.value && !dubiasStatus.value) return { label: '加载中', detail: '正在读取版本' }
  if (selectedEngine.value === 'both') {
    const parts = []
    if (dubiasStatus.value) parts.push({ engine: 'Dubias', version: activeDubias.value, available: true })
    else parts.push({ engine: 'Dubias', version: null, available: false })
    if (fingerprintsAvailable.value) parts.push({ engine: 'ModelTrace', version: activeModeltrace.value, available: true })
    else parts.push({ engine: 'ModelTrace', version: null, available: false })
    return { label: parts.map(part => part.available ? part.version ? `${part.engine} · ${fingerprintLabel(part.version.id)}` : `${part.engine} · 未提供` : `${part.engine} · 暂不可用`).join(' / '), detail: parts.map(part => part.available ? `${part.engine} · ${part.version?.models ?? '—'} 个模型` : `${part.engine} · 读取失败`).join(' / ') }
  }
  const isDubias = selectedEngine.value === 'dubias'
  const source = isDubias ? dubiasStatus.value : fingerprintsAvailable.value
  const active = isDubias ? activeDubias.value : activeModeltrace.value
  if (!source) return { label: '暂不可用', detail: fingerprintError.value || '打开指纹库查看详情' }
  return { label: active ? fingerprintLabel(active.id) : '未提供', detail: `${selectedEngine.value === 'dubias' ? 'Dubias' : 'ModelTrace'} · ${active?.models ?? '—'} 个模型` }
})
function fingerprintLabel(value: string | undefined) { if (!value) return '未提供'; return '版本 ' + value.replace(/^db-/i, '').slice(0, 8) }
function formatDate(value: string | null | undefined) { if (!value) return '暂未安排'; const date = new Date(value); return Number.isNaN(date.getTime()) ? '时间不可用' : dateFormat.format(date) }
function progress(run: RunSummary) { return run.total > 0 ? Math.min(100, Math.max(0, (run.completed / run.total) * 100)) : 0 }
function modelSummary(models: string[]) { if (!models.length) return '未记录模型'; const first = models.slice(0, 2).join('、'); return models.length > 2 ? first + ' 等 ' + models.length + ' 个模型' : first }
async function refresh() {
  const own = ++generation
  loading.value = true
  runsError.value = ''; schedulesError.value = ''; fingerprintError.value = ''
  const [runResult, scheduleResult, fingerprintResult, dubiasResult] = await Promise.allSettled([api.runs({ limit: 5 }), api.schedules(), api.fingerprints(), api.dubias()])
  if (!mounted || own !== generation) return
  if (runResult.status === 'fulfilled') { runs.value = runResult.value.items; runsTotal.value = runResult.value.overall_total } else runsError.value = errorMessage(runResult.reason)
  if (scheduleResult.status === 'fulfilled') schedules.value = scheduleResult.value; else schedulesError.value = errorMessage(scheduleResult.reason)
  if (fingerprintResult.status === 'fulfilled') {
    fingerprintStatus.value = fingerprintResult.value
    engineChoice.value = fingerprintResult.value.selected_engine || 'dubias'
    if (dubiasResult.status === 'fulfilled') dubiasStatus.value = dubiasResult.value
    else { dubiasStatus.value = null; fingerprintError.value = errorMessage(dubiasResult.reason) }
  } else {
    fingerprintError.value = errorMessage(fingerprintResult.reason)
    fingerprintStatus.value = null
    if (dubiasResult.status === 'fulfilled') dubiasStatus.value = dubiasResult.value
    else dubiasStatus.value = null
  }
  loading.value = false
}
onMounted(() => { mounted = true; void refresh() })
onBeforeUnmount(() => { mounted = false; generation++ })
</script>

<template>
  <section class="dashboard" aria-labelledby="dashboard-title">
    <div class="page-heading dashboard-heading"><div><p class="eyebrow"><Activity :size="14" />本地模型工作台</p><h1 id="dashboard-title">概览</h1><p>连接模型、安排检测，并查看最近的结果。</p></div><button class="button refresh-button" :disabled="loading" :aria-busy="loading" aria-label="刷新概览数据" @click="refresh"><RefreshCw :size="16" :class="{ spin: loading }" />刷新</button></div>
    <div class="dashboard-top">
      <section class="dashboard-hero" aria-labelledby="hero-title"><div class="hero-copy"><span class="hero-kicker"><span class="hero-kicker-dot" />仅本地保存</span><h2 id="hero-title">开始一次有依据的模型检测</h2><p>先选择连接和模型，再确认题目与调用规模。测试请求只会在你确认后开始。</p><div class="hero-actions"><button class="button primary hero-primary" @click="emit('start')"><FlaskConical :size="17" />开始测试</button><button class="button hero-secondary" @click="emit('profiles')"><KeyRound :size="16" />管理连接</button></div></div><div class="hero-status"><div class="hero-emblem"><Activity :size="30" :stroke-width="1.8" /></div><span class="badge success"><span class="status-dot" />本地服务已连接</span><span class="hero-version">v{{ version }}</span></div></section>
      <div class="dashboard-stats">
        <button class="dashboard-stat" @click="emit('profiles')"><span class="stat-icon"><KeyRound :size="18" /></span><span class="stat-label">已配置连接</span><strong>{{ profiles.length }}</strong><span class="stat-foot">仅显示数量，不显示密钥</span><ArrowRight :size="15" class="stat-arrow" /></button>
        <button class="dashboard-stat" @click="emit('schedules')"><span class="stat-icon"><CalendarClock :size="18" /></span><span class="stat-label">启用中的计划</span><strong>{{ schedulesError ? '—' : loading ? '…' : enabledSchedules.length }}</strong><span class="stat-foot">{{ schedulesError ? '计划数据暂不可用' : nextSchedule ? '下次 ' + formatDate(nextSchedule.next_run_at) : '可按需安排重复检测' }}</span><ArrowRight :size="15" class="stat-arrow" /></button>
        <button class="dashboard-stat" @click="emit('fingerprints')"><span class="stat-icon"><Fingerprint :size="18" /></span><span class="stat-label">当前指纹库</span><strong class="stat-version" :class="{ 'stat-both': selectedEngine === 'both' }">{{ fingerprintCard.label }}</strong><span class="stat-foot">{{ fingerprintCard.detail }}</span><span v-if="fingerprintError" class="visually-hidden" role="alert">{{ fingerprintError }}</span><ArrowRight :size="15" class="stat-arrow" /></button>
        <div class="dashboard-stat dashboard-catalog"><span class="stat-icon"><FlaskConical :size="18" /></span><span class="stat-label">可选测试项目</span><strong>{{ catalog?.cases.length ?? '—' }}</strong><span class="stat-foot">按能力、兼容性与作品分项检测</span></div>
      </div>
    </div>
    <div class="dashboard-lower">
      <section class="panel dashboard-panel recent-panel" aria-labelledby="recent-title"><header class="dashboard-panel-heading"><div><span class="panel-icon"><Clock3 :size="17" /></span><div><h2 id="recent-title">最近测试</h2><p>最多显示最近 5 条</p></div></div><button class="text-button" @click="emit('start')">新建测试<ArrowRight :size="14" /></button></header>
        <div v-if="runsError" class="dashboard-feedback error-feedback" role="alert"><CircleAlert :size="17" /><span>{{ runsError }}</span><button class="text-button" @click="refresh">重试</button></div>
        <div v-else-if="loading && recentRuns.length === 0" class="dashboard-empty" role="status"><LoaderCircle :size="20" class="spin" /><span>正在读取近期记录…</span></div>
        <div v-else-if="recentRuns.length === 0" class="dashboard-empty"><span class="empty-mark"><Clock3 :size="21" /></span><strong>还没有测试记录</strong><span>运行第一次检测后，结果会显示在这里。</span><button class="button primary" @click="emit('start')"><FlaskConical :size="16" />开始测试</button></div>
        <TransitionGroup v-else name="run-item" tag="div" class="run-list"><button v-for="run in recentRuns" :key="run.id" class="run-row" @click="emit('openRun', run.id)"><span class="run-mark" :class="run.status"><Activity v-if="run.status === 'running' || run.status === 'queued'" :size="17" /><Clock3 v-else :size="17" /></span><span class="run-main"><span class="run-meta"><strong>{{ run.profile_name || '本地连接' }}</strong><span>{{ formatDate(run.created_at) }}</span></span><span class="run-models">{{ modelSummary(run.models) }}</span></span><span class="run-progress"><span class="run-progress-label"><span class="badge" :class="run.status">{{ statusLabels[run.status] }}</span><span>{{ run.completed }} / {{ run.total }} 项</span></span><span class="progress-track" aria-hidden="true"><span :style="{ width: progress(run) + '%' }" /></span></span><ArrowRight :size="16" class="run-arrow" /></button></TransitionGroup>
        <footer v-if="recentRuns.length > 0" class="dashboard-panel-footer"><span>本地共 {{ runsTotal }} 条记录，此处仅请求最近 5 条摘要</span><button class="text-button" @click="emit('openRun', recentRuns[0].id)">打开最新结果<ArrowRight :size="14" /></button></footer>
      </section>
      <aside class="dashboard-side">
        <section class="panel dashboard-panel" aria-labelledby="next-title"><header class="dashboard-panel-heading"><div><span class="panel-icon"><CalendarClock :size="17" /></span><div><h2 id="next-title">定时检测</h2><p>已启用 {{ schedulesError ? '—' : loading ? '…' : enabledSchedules.length }} 个计划</p></div></div><button class="icon-button" aria-label="管理定时计划" @click="emit('schedules')"><ArrowRight :size="16" /></button></header>
          <div v-if="schedulesError" class="dashboard-side-body" role="alert"><p class="dashboard-inline-error"><CircleAlert :size="16" />{{ schedulesError }}</p><button class="text-button" @click="refresh">重试读取<ArrowRight :size="14" /></button></div>
          <div v-else-if="nextSchedule" class="dashboard-side-body"><span class="next-label">下一次运行</span><strong class="next-time">{{ formatDate(nextSchedule.next_run_at) }}</strong><span class="next-name">{{ nextSchedule.name }}</span><button class="text-button" @click="emit('schedules')">查看计划<ArrowRight :size="14" /></button></div>
          <div v-else-if="!loading" class="dashboard-side-body"><span class="empty-mark"><CalendarClock :size="20" /></span><strong>暂无启用计划</strong><span class="muted">需要定期检测时，可以创建计划并确认调用规模。</span><button class="text-button" @click="emit('schedules')">管理定时测试<ArrowRight :size="14" /></button></div>
          <div v-else class="dashboard-side-body" role="status"><LoaderCircle :size="19" class="spin" />正在读取计划…</div>
        </section>
        <section class="panel dashboard-panel" aria-labelledby="connection-title"><header class="dashboard-panel-heading"><div><span class="panel-icon"><KeyRound :size="17" /></span><div><h2 id="connection-title">连接概况</h2><p>连接名称与探活状态</p></div></div><button class="icon-button" aria-label="管理连接" @click="emit('profiles')"><ArrowRight :size="16" /></button></header>
          <div v-if="profiles.length === 0" class="dashboard-side-body"><span class="empty-mark"><KeyRound :size="20" /></span><strong>还没有配置连接</strong><span class="muted">添加 API 连接后即可获取模型并开始检测。</span><button class="button primary" @click="emit('profiles')">添加连接</button></div>
          <div v-else class="profile-list"><div v-for="profile in profiles.slice(0, 3)" :key="profile.id" class="profile-row"><span class="profile-mark"><KeyRound :size="15" /></span><span class="profile-main"><strong>{{ profile.name }}</strong><span>{{ profile.protocol }}<template v-if="profile.last_probe"> · {{ profile.last_probe.model }}</template></span></span><span v-if="profile.last_probe" class="badge" :class="profile.last_probe.ok ? 'success' : 'error'">{{ profile.last_probe.ok ? '探活成功' : '探活失败' }}</span><span v-else class="badge neutral">未探活</span></div><button class="text-button profile-more" @click="emit('profiles')">管理连接<ArrowRight :size="14" /></button></div>
        </section>
      </aside>
    </div>
  </section>
</template>

<style scoped>
.dashboard { --dash-gap: 18px; min-width: 0; animation: dashboard-enter .48s cubic-bezier(.2,.75,.25,1) both; }
.dashboard-heading { margin-bottom: 20px; }
.dashboard-heading .eyebrow { color: var(--primary-text); }
.dashboard-top { display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(320px, 1fr); gap: var(--dash-gap); align-items: stretch; }
.dashboard-hero { position: relative; min-height: 278px; display: flex; align-items: stretch; justify-content: space-between; gap: 20px; padding: 32px; overflow: hidden; border: 1px solid color-mix(in srgb, var(--primary) 18%, var(--border)); border-radius: 24px; background: radial-gradient(circle at 94% 48%, color-mix(in srgb, var(--primary) 16%, transparent) 0 16%, transparent 16.5%), linear-gradient(125deg, var(--surface) 0%, var(--surface) 60%, var(--primary-soft) 100%); box-shadow: 0 16px 34px color-mix(in srgb, var(--primary) 9%, transparent); animation: card-enter .55s .04s both; }
.dashboard-hero::before { content: ''; position: absolute; inset: -45%; background: linear-gradient(112deg, transparent 43%, color-mix(in srgb, var(--primary) 18%, transparent) 50%, transparent 57%); transform: translateX(-45%) rotate(8deg); animation: hero-sheen 6.5s ease-in-out infinite; pointer-events: none; }
.dashboard-hero::after { content: ''; position: absolute; width: 240px; height: 240px; right: -110px; top: -130px; border-radius: 50%; background: color-mix(in srgb, var(--primary) 16%, transparent); filter: blur(2px); animation: hero-glow 6s ease-in-out infinite alternate; pointer-events: none; }
.hero-copy { position: relative; z-index: 1; max-width: 510px; display: flex; flex-direction: column; align-items: flex-start; justify-content: center; }
.hero-kicker { display: inline-flex; align-items: center; gap: 8px; margin-bottom: 17px; padding: 6px 11px; border-radius: 999px; background: var(--primary-soft); color: var(--primary-text); font-size: calc(11px * var(--font-scale, 1)); font-weight: 650; }
.hero-kicker-dot { width: 7px; height: 7px; border-radius: 50%; background: var(--success); box-shadow: 0 0 0 4px color-mix(in srgb, var(--success) 12%, transparent); }
.hero-copy h2 { font-size: calc(25px * var(--font-scale, 1)); line-height: 1.35; letter-spacing: 0; }
.hero-copy p { max-width: 460px; margin-top: 12px; color: var(--muted); font-size: calc(13px * var(--font-scale, 1)); }
.hero-actions { display: flex; gap: 10px; flex-wrap: wrap; margin-top: 22px; }
.hero-primary { min-height: 44px; padding-inline: 19px; }
.hero-secondary { background: color-mix(in srgb, var(--surface) 82%, transparent); }
.hero-status { position: relative; z-index: 1; flex: 0 0 150px; display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.hero-emblem { position: relative; display: grid; place-items: center; width: 88px; height: 88px; border: 1px solid color-mix(in srgb, var(--primary) 20%, var(--border)); border-radius: 28px; background: var(--surface); color: var(--primary); box-shadow: 0 10px 24px color-mix(in srgb, var(--primary) 14%, transparent); animation: emblem-float 3.6s ease-in-out infinite; transition: box-shadow .3s ease; }
.hero-emblem::before { content: ''; position: absolute; inset: -8px; border: 1px solid color-mix(in srgb, var(--primary) 30%, transparent); border-radius: 32px; animation: emblem-ring 2.4s ease-out infinite; }
.dashboard-hero:hover .hero-emblem { box-shadow: 0 12px 28px color-mix(in srgb, var(--primary) 22%, transparent), 0 0 0 5px color-mix(in srgb, var(--primary) 8%, transparent); }
.hero-status .badge { color: var(--success); background: var(--success-soft); }
.hero-status .status-dot { width: 6px; height: 6px; flex-basis: 6px; }
.hero-version { font-variant-numeric: tabular-nums; }
.dashboard-stats { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--dash-gap); }
.dashboard-stat { position: relative; display: flex; min-height: 130px; flex-direction: column; align-items: flex-start; padding: 18px 20px; border: 1px solid var(--border); border-radius: 20px; background: linear-gradient(145deg, var(--surface) 55%, var(--primary-soft) 145%); color: var(--text); text-align: left; box-shadow: 0 8px 20px color-mix(in srgb, var(--text) 4%, transparent); transition: transform .22s cubic-bezier(.2,.75,.25,1), border-color .22s, box-shadow .22s, background .22s; animation: card-enter .55s backwards; }
.dashboard-stat:nth-child(1) { animation-delay: .08s; } .dashboard-stat:nth-child(2) { animation-delay: .14s; } .dashboard-stat:nth-child(3) { animation-delay: .2s; } .dashboard-stat:nth-child(4) { animation-delay: .26s; }
button.dashboard-stat { cursor: pointer; }
.dashboard-stat:hover { transform: translateY(-6px); border-color: color-mix(in srgb, var(--primary) 45%, var(--border)); background: linear-gradient(145deg, var(--surface) 38%, var(--primary-soft) 135%); box-shadow: 0 18px 34px color-mix(in srgb, var(--primary) 15%, transparent), 0 0 0 3px color-mix(in srgb, var(--primary) 8%, transparent); }
.dashboard-stat:active { transform: translateY(-1px) scale(.985); background: var(--surface-subtle); }
.dashboard-catalog { cursor: default; }
.stat-icon { position: absolute; top: 17px; right: 18px; display: grid; place-items: center; width: 34px; height: 34px; border-radius: 12px; background: var(--primary-soft); color: var(--primary-text); transition: transform .32s cubic-bezier(.2,.8,.25,1.15), background .22s, box-shadow .22s; }
.dashboard-stat:hover .stat-icon { transform: rotate(-14deg) scale(1.14); background: var(--selected); box-shadow: 0 6px 14px color-mix(in srgb, var(--primary) 16%, transparent); }
.stat-label { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-weight: 550; }
.stat-both { white-space: normal !important; overflow: visible !important; font-size: calc(11px * var(--font-scale, 1)) !important; line-height: 1.55 !important; }
.dashboard-stat > strong { margin-top: 7px; font-size: calc(28px * var(--font-scale, 1)); line-height: 1.2; font-variant-numeric: tabular-nums; }
.dashboard-stat > strong.stat-version { max-width: 75%; overflow: hidden; font-size: calc(15px * var(--font-scale, 1)); text-overflow: ellipsis; white-space: nowrap; }
.stat-foot { margin-top: auto; max-width: 88%; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); line-height: 1.45; }
.stat-arrow { position: absolute; right: 17px; bottom: 15px; color: var(--muted); opacity: .75; transition: transform .2s, color .2s; }
.dashboard-stat:hover .stat-arrow { transform: translateX(3px); color: var(--primary-text); }
.dashboard-lower { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(300px, .8fr); gap: var(--dash-gap); align-items: start; margin-top: var(--dash-gap); }
.dashboard-panel { overflow: hidden; border-radius: 20px; box-shadow: 0 9px 23px color-mix(in srgb, var(--text) 4%, transparent); animation: card-enter .58s .25s both; }
.dashboard-panel-heading { display: flex; min-height: 76px; align-items: center; justify-content: space-between; gap: 12px; padding: 16px 20px; border-bottom: 1px solid var(--border); }
.dashboard-panel-heading > div { display: flex; min-width: 0; align-items: center; gap: 11px; }
.dashboard-panel-heading h2 { font-size: calc(14px * var(--font-scale, 1)); }
.dashboard-panel-heading p { margin-top: 3px; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.panel-icon { display: grid; flex: 0 0 34px; place-items: center; width: 34px; height: 34px; border-radius: 10px; background: var(--surface-subtle); color: var(--primary-text); transition: transform .26s cubic-bezier(.2,.75,.25,1.1), background .22s, color .22s; }
.dashboard-panel:hover .panel-icon { transform: rotate(-10deg) scale(1.08); background: var(--primary-soft); }
.run-list { padding: 3px 14px; }
.run-row { display: grid; width: 100%; grid-template-columns: 40px minmax(0, 1fr) minmax(125px, .6fr) 20px; gap: 12px; align-items: center; padding: 13px 7px; border: 0; border-bottom: 1px solid var(--border); background: transparent; color: var(--text); text-align: left; transition: background .18s, transform .18s; }
.run-row:last-child { border-bottom: 0; }
.run-row:hover { transform: translateX(3px); background: var(--surface-subtle); }
.run-mark { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 13px; background: var(--primary-soft); color: var(--primary-text); transition: transform .2s; }
.run-row:hover .run-mark { transform: rotate(-10deg) scale(1.08); background: var(--selected); }
.run-mark.running, .run-mark.queued { background: var(--warning-soft); color: var(--warning); }
.run-mark.completed { background: var(--success-soft); color: var(--success); }
.run-mark.cancelled, .run-mark.interrupted { background: var(--surface-subtle); color: var(--muted); }
.run-main, .run-meta { display: flex; min-width: 0; }
.run-main { flex-direction: column; gap: 4px; }
.run-meta { align-items: baseline; justify-content: space-between; gap: 10px; }
.run-meta strong { overflow: hidden; font-size: calc(12px * var(--font-scale, 1)); text-overflow: ellipsis; white-space: nowrap; }
.run-meta > span, .run-models { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.run-models { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.run-progress { display: grid; gap: 7px; }
.run-progress-label { display: flex; align-items: center; justify-content: space-between; gap: 7px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.progress-track { display: block; height: 5px; overflow: hidden; border-radius: 999px; background: var(--surface-subtle); }
.progress-track > span { display: block; height: 100%; border-radius: inherit; background: var(--primary); transition: width .65s cubic-bezier(.2,.75,.25,1); }
.run-arrow { color: var(--muted); transition: transform .18s, color .18s; }
.run-row:hover .run-arrow { transform: translateX(3px); color: var(--primary-text); }
.run-item-enter-active, .run-item-leave-active, .run-item-move { transition: opacity .25s, transform .25s; } .run-item-enter-from, .run-item-leave-to { opacity: 0; transform: translateY(8px); }
.dashboard-panel-footer { display: flex; justify-content: space-between; gap: 10px; align-items: center; padding: 12px 20px; border-top: 1px solid var(--border); color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.dashboard-side { display: grid; gap: var(--dash-gap); }
.dashboard-side-body { display: flex; min-height: 135px; flex-direction: column; align-items: flex-start; justify-content: center; gap: 8px; padding: 18px 20px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.dashboard-side-body > strong { color: var(--text); font-size: calc(13px * var(--font-scale, 1)); }
.dashboard-side-body .text-button { margin-top: 4px; }
.next-label { font-size: calc(10px * var(--font-scale, 1)); }
.next-time { color: var(--text); font-size: calc(22px * var(--font-scale, 1)); font-variant-numeric: tabular-nums; }
.next-name { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.empty-mark { display: grid; place-items: center; width: 36px; height: 36px; border-radius: 13px; background: var(--surface-subtle); color: var(--muted); }
.profile-list { padding: 5px 16px 12px; }
.profile-row { display: flex; min-width: 0; align-items: center; gap: 10px; padding: 12px 2px; border-bottom: 1px solid var(--border); }
.profile-mark { display: grid; flex: 0 0 32px; place-items: center; width: 32px; height: 32px; border-radius: 11px; background: var(--primary-soft); color: var(--primary-text); }
.profile-main { display: flex; min-width: 0; flex: 1; flex-direction: column; gap: 3px; }
.profile-main strong, .profile-main > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.profile-main strong { color: var(--text); font-size: calc(11px * var(--font-scale, 1)); }
.profile-main > span { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.profile-row .badge { font-size: calc(11px * var(--font-scale, 1)); }
.profile-more { margin: 11px 2px 0 auto; }
.dashboard-feedback { display: flex; gap: 9px; align-items: flex-start; padding: 16px 19px; font-size: calc(11px * var(--font-scale, 1)); }
.dashboard-feedback span { flex: 1; overflow-wrap: anywhere; }
.error-feedback { color: var(--danger); }
.dashboard-empty { display: flex; min-height: 210px; flex-direction: column; align-items: center; justify-content: center; gap: 9px; padding: 24px; color: var(--muted); text-align: center; font-size: calc(11px * var(--font-scale, 1)); }
.dashboard-empty > strong { color: var(--text); font-size: calc(14px * var(--font-scale, 1)); }
.dashboard-empty .button { margin-top: 5px; }
.dashboard-inline-error { display: flex; align-items: flex-start; gap: 7px; color: var(--danger); overflow-wrap: anywhere; }
@keyframes dashboard-enter { from { opacity: 0; transform: translateY(9px); } to { opacity: 1; transform: translateY(0); } }
@keyframes card-enter { from { opacity: 0; transform: translateY(14px) scale(.985); } to { opacity: 1; transform: translateY(0) scale(1); } }
@keyframes emblem-float { 0%, 100% { transform: translateY(0) rotate(0); } 50% { transform: translateY(-6px) rotate(-4deg); } }
@keyframes emblem-ring { 0% { transform: scale(.92); opacity: .75; } 100% { transform: scale(1.24); opacity: 0; } }
@keyframes hero-glow { from { transform: translate(0, 0) scale(.88); opacity: .55; } to { transform: translate(-25px, 20px) scale(1.2); opacity: 1; } }
@keyframes hero-sheen { 0%, 16% { transform: translateX(-48%) rotate(8deg); opacity: 0; } 38% { opacity: 1; } 62%, 100% { transform: translateX(48%) rotate(8deg); opacity: 0; } }
@media (max-width: 1100px) { .dashboard-top { grid-template-columns: minmax(0, 1.2fr) minmax(285px, 1fr); } .dashboard-lower { grid-template-columns: minmax(0, 1.15fr) minmax(270px, .85fr); } .dashboard-hero { padding: 25px; } .hero-status { flex-basis: 120px; } .run-row { grid-template-columns: 36px minmax(0, 1fr) minmax(110px, .55fr) 17px; gap: 8px; } }
@media (max-width: 900px) { .dashboard-top { grid-template-columns: minmax(0, 1fr); } .dashboard-stats { grid-template-columns: repeat(4, minmax(0, 1fr)); } .dashboard-stat { min-height: 122px; padding: 15px; } .stat-foot { max-width: 100%; } .stat-icon { top: 13px; right: 13px; width: 30px; height: 30px; } .dashboard-lower { grid-template-columns: minmax(0, 1fr); } .dashboard-side { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
@media (max-width: 560px) { .dashboard { --dash-gap: 12px; } .dashboard-heading { align-items: center; } .dashboard-hero { min-height: 0; flex-direction: column-reverse; gap: 15px; padding: 22px; border-radius: 20px; } .hero-status { width: 100%; flex-basis: auto; flex-direction: row; justify-content: flex-start; gap: 9px; } .hero-emblem { width: 42px; height: 42px; border-radius: 14px; } .hero-emblem svg { width: 20px; } .hero-version { margin-left: auto; } .hero-kicker { margin-bottom: 12px; } .hero-copy h2 { font-size: calc(21px * var(--font-scale, 1)); } .hero-copy p { font-size: calc(11px * var(--font-scale, 1)); } .dashboard-stats { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 10px; } .dashboard-stat { min-height: 115px; padding: 14px; border-radius: 16px; } .dashboard-stat > strong { font-size: calc(24px * var(--font-scale, 1)); } .dashboard-stat > strong.stat-version { font-size: calc(12px * var(--font-scale, 1)); } .stat-label, .stat-foot { font-size: calc(10px * var(--font-scale, 1)); } .stat-icon { display: none; } .dashboard-side { grid-template-columns: minmax(0, 1fr); } .dashboard-panel-heading { padding: 14px; } .run-list { padding-inline: 9px; } .run-row { grid-template-columns: 34px minmax(0, 1fr) 18px; gap: 9px; padding: 12px 3px; } .run-progress { grid-column: 2; } .run-arrow { grid-column: 3; grid-row: 1 / 3; } .run-meta { align-items: flex-start; flex-direction: column; gap: 2px; } .run-progress-label { font-size: calc(11px * var(--font-scale, 1)); } .dashboard-panel-footer { align-items: flex-start; flex-direction: column; padding: 12px 14px; } }
</style>

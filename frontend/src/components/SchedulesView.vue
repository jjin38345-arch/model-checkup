<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CalendarClock, ChevronDown, CircleAlert, Clock3, LoaderCircle, Pause, PencilLine, Play, Trash2 } from 'lucide-vue-next'
import type { Profile, Schedule, SchedulePreview, ScheduleResult, ScheduleStatus } from '../types'
import { api } from '../api'
import { dateTime, errorMessage } from '../utils'
import { scheduleResultSummary, scheduleBudget, scheduleStatistics } from '../schedule'
import ScheduleDialog from './ScheduleDialog.vue'
import ModalDialog from './ModalDialog.vue'
import ScheduleCostConfirmation from './ScheduleCostConfirmation.vue'

const props = defineProps<{ profiles: Profile[]; sourceRunId?: string }>()
const emit = defineEmits<{ openRun: [id: string]; notify: [message: string]; sourceConsumed: [] }>()
const dialogSourceRunId = ref(props.sourceRunId || '')
const schedules = ref<Schedule[]>([])
const loading = ref(true)
const error = ref('')
const busyId = ref('')
const editing = ref<Schedule | null>(null)
const creating = ref(false)
const deleteTarget = ref<Schedule | null>(null)
const deleteBusy = ref(false)
const deleteError = ref('')
const expanded = ref<string[]>([])
const enableTarget = ref<Schedule | null>(null)
const enablePreview = ref<SchedulePreview | null>(null)
const enableError = ref('')
const activeSchedules = computed(() => schedules.value.filter(item => !item.deleted_at))
const archivedSchedules = computed(() => schedules.value.filter(item => !!item.deleted_at))
const scheduleCount = computed(() => activeSchedules.value.length)
const closeDialog = () => { creating.value = false; editing.value = null; dialogSourceRunId.value = '' }
watch(() => props.sourceRunId, value => { if (value) { dialogSourceRunId.value = value; creating.value = true; emit('sourceConsumed') } }, { immediate: true })
const statusLabels: Record<ScheduleStatus, string> = { passed: '成功', completed: '已完成', failed: '失败', skipped_locked: '保险箱锁定，已跳过', skipped_offline: '服务离线，已跳过', skipped_busy: '已有任务，已跳过', cancelled: '已取消', needs_confirmation: '待重新确认' }
const statusClass = (status: ScheduleResult['status']) => ['passed', 'completed'].includes(status) ? 'success' : status === 'failed' ? 'error' : status === 'needs_confirmation' ? 'review' : 'neutral'
function statusLabel(schedule: Schedule, status: ScheduleResult['status']) {
  if (schedule.kind === 'run' && status === 'passed') return '已完成'
  return statusLabels[status]
}
const enabledCount = computed(() => activeSchedules.value.filter(item => item.enabled && !item.needs_confirmation).length)
const pendingCount = computed(() => activeSchedules.value.filter(item => item.needs_confirmation).length)
const archiveOpen = ref(false)
const visiblePlans = computed(() => (archiveOpen.value ? archivedSchedules.value : activeSchedules.value).map(schedule => ({
  schedule, stats: scheduleStatistics(schedule.history || []), latest: schedule.history?.[0],
  profile: props.profiles.find(item => item.id === (schedule.config?.profile_id || schedule.profile_id)),
})))
function enableLabel(schedule: Schedule) {
  return schedule.needs_confirmation ? '重新确认' : schedule.enabled ? '暂停' : '启用'
}
function isExpanded(id: string) { return expanded.value.includes(id) }
function toggleHistory(id: string) {
  expanded.value = isExpanded(id) ? expanded.value.filter(item => item !== id) : [...expanded.value, id]
}

// 列表已带保留范围内的历史。刷新一次即可更新所有展开项，不再给每个计划重复请求。
let listGeneration = 0
let disposed = false
let refreshing = false
async function load(silent = false) {
  const own = ++listGeneration
  refreshing = true
  if (!silent) loading.value = true
  try {
    const result = await api.schedules()
    if (disposed || own !== listGeneration) return
    schedules.value = result; error.value = ''
  } catch (e) { if (!disposed && own === listGeneration) error.value = errorMessage(e) }
  finally { if (own === listGeneration) { refreshing = false; loading.value = false } }
}
function poll() {
  if (document.visibilityState !== 'visible' || refreshing || busyId.value || editing.value || creating.value || deleteTarget.value || enableTarget.value) return
  void load(true)
}
function updateCard(schedule: Schedule) {
  // 保存期间返还的旧轮询不能覆盖已确认额度或启用状态。
  listGeneration++; refreshing = false; loading.value = false
  const index = schedules.value.findIndex(item => item.id === schedule.id)
  if (index < 0) schedules.value = [schedule, ...schedules.value]
  else schedules.value[index] = schedule
}
function onSaved(schedule: Schedule) {
  updateCard(schedule)
  archiveOpen.value = false
  closeDialog()
  emit('notify', schedule.enabled ? '定时计划已保存并启用。' : '定时计划已保存为暂停状态。')
}
async function setEnabled(schedule: Schedule, enabled: boolean) {
  if (busyId.value || deleteBusy.value || schedule.deleted_at) return
  busyId.value = schedule.id; error.value = ''; enableError.value = ''
  try {
    if (enabled) {
      enableTarget.value = schedule
      const preview = await api.previewScheduleUpdate(schedule.id, { enabled: true })
      if (!disposed) enablePreview.value = preview
    } else {
      const updated = await api.updateSchedule(schedule.id, { enabled: false })
      if (disposed) return
      updateCard(updated)
      emit('notify', '定时计划已暂停。')
    }
  } catch (e) {
    error.value = errorMessage(e); enableTarget.value = null; enablePreview.value = null
  } finally { busyId.value = '' }
}
function closeEnable() {
  if (busyId.value) return
  enableTarget.value = null; enablePreview.value = null; enableError.value = ''
}
async function confirmEnable() {
  if (!enableTarget.value || !enablePreview.value || busyId.value || enableError.value) return
  const schedule = enableTarget.value
  busyId.value = schedule.id
  try {
    const updated = await api.updateSchedule(schedule.id, { enabled: true, confirmation: { ...enablePreview.value.confirmation, accepted: true } })
    if (disposed) return
    updateCard(updated)
    enableTarget.value = null; enablePreview.value = null
    emit('notify', '已按确认的频率与单轮额度启用计划。')
  } catch (e) { enableError.value = `${errorMessage(e)} 请返回列表核对状态后重新预览。` }
  finally { busyId.value = '' }
}
function askDelete(schedule: Schedule) { deleteError.value = ''; deleteTarget.value = schedule }
async function removeSchedule() {
  const target = deleteTarget.value
  if (!target || deleteBusy.value) return
  deleteBusy.value = true; deleteError.value = ''
  try {
    await api.deleteSchedule(target.id)
    if (disposed) return
    await load()
    deleteTarget.value = null
    emit('notify', '定时计划已归档，计划快照与执行历史已保留。')
  }
  catch (e) { deleteError.value = errorMessage(e) }
  finally { deleteBusy.value = false }
}
function onDeleteClose() { if (!deleteBusy.value) deleteTarget.value = null }
let pollTimer: ReturnType<typeof setInterval> | undefined
function onVisibility() { if (document.visibilityState === 'visible') void poll() }
onMounted(() => { void load(); pollTimer = setInterval(() => { void poll() }, 5000); document.addEventListener('visibilitychange', onVisibility) })
onBeforeUnmount(() => { disposed = true; listGeneration++; clearInterval(pollTimer); document.removeEventListener('visibilitychange', onVisibility) })
</script>

<template>
  <section class="view schedules-view">
    <header class="page-heading">
      <div><span class="eyebrow">SCHEDULED TESTS</span><h1>定时测试</h1><p>本地服务解锁后按间隔运行。离线、锁定或忙碌时跳过，不补跑。</p></div>
      <button class="button primary" :disabled="!!busyId" @click="creating = true"><CalendarClock :size="17" />新建计划</button>
    </header>
    <div class="schedule-filter">
      <div class="button-row" role="group" aria-label="计划范围">
        <button class="button small-button" :class="{ primary: !archiveOpen }" :aria-pressed="!archiveOpen" @click="archiveOpen = false">我的计划 {{ scheduleCount }}</button>
        <button class="button small-button" :class="{ primary: archiveOpen }" :aria-pressed="archiveOpen" @click="archiveOpen = true">已归档 {{ archivedSchedules.length }}</button>
      </div>
      <span v-if="archiveOpen" class="muted small">仅供查阅，不再执行</span>
      <span v-else class="muted small">已启用 {{ enabledCount }} · 待重新确认 {{ pendingCount }} · 本地时间</span>
    </div>
    <div v-if="error" class="alert error" role="alert"><CircleAlert :size="17" />{{ error }}<button class="text-button push-right" :disabled="loading" @click="load()">重试</button></div>
    <div v-if="loading && !schedules.length" class="panel empty-state"><LoaderCircle :size="25" class="spin" /><p>正在读取定时计划…</p></div>
    <div v-else-if="!visiblePlans.length && !error" class="panel empty-state">
      <span class="empty-icon"><Clock3 :size="28" /></span><h3>{{ archiveOpen ? '暂无归档计划' : '还没有定时计划' }}</h3>
      <template v-if="!archiveOpen"><p>新建探活计划，或从已有报告创建整份重测。默认暂停，启用前确认费用。</p><button class="button primary" @click="creating = true">创建第一个计划</button></template>
    </div>
    <div v-else class="schedule-list">
      <article v-for="{ schedule, latest, stats, profile } in visiblePlans" :key="schedule.id" class="panel schedule-card" :class="{ pending: !archiveOpen && schedule.needs_confirmation }">
        <header class="schedule-header">
          <div class="schedule-title">
            <span class="small-icon"><CalendarClock :size="19" /></span>
            <div><h2>{{ schedule.name }}</h2><p class="muted small">{{ schedule.kind === 'run' ? '整份重测' : '定时探活' }} · 每 {{ schedule.interval_minutes }} 分钟 · {{ profile?.name || '原连接不可用' }}</p></div>
          </div>
          <span v-if="schedule.deleted_at" class="badge neutral">已归档 · {{ dateTime(schedule.deleted_at) }}</span>
          <span v-else-if="schedule.needs_confirmation" class="badge review">待重新确认</span>
          <span v-else class="badge" :class="schedule.enabled ? 'success' : 'neutral'">{{ schedule.enabled ? '已启用' : '已暂停' }}</span>
        </header>
        <div v-if="schedule.needs_confirmation && !archiveOpen" class="alert warning"><CircleAlert :size="17" /><span>{{ schedule.confirmation_reason || '配置或额度需要重新核对。' }} 确认前不执行、不收费。</span></div>
        <dl class="schedule-facts">
          <div v-if="!archiveOpen"><dt><Clock3 :size="14" />下次运行</dt><dd class="next-time">{{ schedule.needs_confirmation ? '等待确认' : schedule.enabled && schedule.next_run_at ? dateTime(schedule.next_run_at) : '未安排' }}</dd></div>
          <div><dt>{{ schedule.needs_confirmation ? '上次确认额度 / 轮' : '单轮额度' }}{{ !schedule.needs_confirmation && schedule.confirmed_worst_requests != null ? ' · 已确认' : '' }}</dt><dd>{{ scheduleBudget(schedule) }}</dd></div>
          <div><dt>{{ schedule.kind === 'probe' ? '探活模型' : '来源报告' }}</dt><dd><button v-if="schedule.kind === 'run' && schedule.source_run_id" class="text-button mono" :title="schedule.source_run_id" @click="emit('openRun', schedule.source_run_id)">{{ schedule.source_run_id.slice(0, 12) }}</button><span v-else class="mono">{{ schedule.model || '未记录' }}</span></dd></div>
        </dl>
        <div v-if="latest" class="latest small">
          <span class="muted">最近 · {{ dateTime(latest.at) }}</span><span class="badge" :class="statusClass(latest.status)">{{ statusLabel(schedule, latest.status) }}</span>
          <span v-if="latest.error || latest.reason" class="reason">{{ latest.error || latest.reason }}</span>
          <span v-if="latest.display_result_counts || latest.result_counts" class="muted">{{ scheduleResultSummary(latest) }}</span>
          <button v-if="latest.run_id" class="text-button" @click="emit('openRun', latest.run_id)">查看报告</button>
        </div>
        <p v-else-if="schedule.last_status && !schedule.needs_confirmation" class="muted small">最近{{ schedule.last_run_at ? ` · ${dateTime(schedule.last_run_at)}` : '' }} · {{ statusLabel(schedule, schedule.last_status) }}</p>
        <p class="muted small stats">{{ schedule.kind === 'probe' ? '探活成功率' : '执行完成率' }} <strong>{{ stats.successRate == null ? '—' : `${stats.successRate}%` }}</strong> · 平均耗时 <strong>{{ stats.averageMs == null ? '—' : `${stats.averageMs} ms` }}</strong> · 最近{{ schedule.kind === 'probe' ? '成功' : '完成' }} <strong>{{ stats.lastSuccessAt ? dateTime(stats.lastSuccessAt) : '—' }}</strong></p>
        <div class="schedule-actions">
          <button class="text-button" :aria-expanded="isExpanded(schedule.id)" @click="toggleHistory(schedule.id)"><ChevronDown :size="15" :class="{ rotated: isExpanded(schedule.id) }" />{{ isExpanded(schedule.id) ? '收起历史' : '运行历史' }} · {{ schedule.history?.length || 0 }} / {{ schedule.max_results }}</button>
          <div v-if="!archiveOpen" class="button-row">
            <button class="button small-button" :class="{ primary: schedule.needs_confirmation }" :disabled="!!busyId" :aria-label="`${enableLabel(schedule)}计划 ${schedule.name}`" @click="setEnabled(schedule, !!schedule.needs_confirmation || !schedule.enabled)">
              <LoaderCircle v-if="busyId === schedule.id" :size="14" class="spin" /><Pause v-else-if="schedule.enabled" :size="14" /><Play v-else :size="14" />{{ enableLabel(schedule) }}
            </button>
            <button class="button small-button" :disabled="!!busyId" @click="editing = schedule"><PencilLine :size="14" />编辑</button>
            <button class="button small-button danger-outline" :disabled="!!busyId" @click="askDelete(schedule)"><Trash2 :size="14" />归档</button>
          </div>
        </div>
        <div v-if="isExpanded(schedule.id)" class="schedule-history">
          <p v-if="!schedule.history?.length" class="small muted">没有保留的运行历史。</p>
          <div v-for="(item, index) in schedule.history" :key="item.id || `${item.at}-${index}`" class="entry small">
            <span>{{ dateTime(item.at) }}</span><span class="badge" :class="statusClass(item.status)">{{ statusLabel(schedule, item.status) }}</span>
            <div><span class="reason">{{ item.error || item.reason }}</span><span v-if="item.display_result_counts || item.result_counts" class="muted">{{ scheduleResultSummary(item) }}</span></div>
            <span class="mono muted">{{ item.total_ms == null ? '—' : `${Math.round(item.total_ms)} ms` }}</span>
            <button v-if="item.run_id" class="text-button mono" @click="emit('openRun', item.run_id)">{{ item.run_id.slice(0, 10) }}</button>
          </div>
        </div>
      </article>
    </div>
    <p class="page-footnote">关闭浏览器不会停止本地服务。统计只看保留的实际执行，不包括跳过；完成整份重测不等于各题都通过。归档会停止计划，并保留快照、历史和报告。</p>
    <ScheduleCostConfirmation v-if="enablePreview" :preview="enablePreview" :name="enableTarget?.name" :busy="busyId === enableTarget?.id" :error="enableError" @confirm="confirmEnable" @cancel="closeEnable" />
    <ScheduleDialog v-if="creating || editing" :profiles="props.profiles" :schedule="editing" :source-run-id="dialogSourceRunId" @close="closeDialog" @saved="onSaved" />
    <ModalDialog v-if="deleteTarget" title="归档这个定时计划？" :busy="deleteBusy" @close="onDeleteClose"><p>将归档计划「<strong>{{ deleteTarget.name }}</strong>」并立即停止后续执行。</p><p class="muted">计划快照、执行历史与已生成报告都会保留，可在归档区查看。</p><div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div><template #footer><button class="button" :disabled="deleteBusy" @click="onDeleteClose">取消</button><button class="button danger" :disabled="deleteBusy" @click="removeSchedule"><LoaderCircle v-if="deleteBusy" :size="16" class="spin" />确认归档计划</button></template></ModalDialog>
  </section>
</template>

<style scoped>
.schedules-view { overflow-wrap: anywhere; }
.schedule-filter, .schedule-header, .schedule-title, .schedule-actions, .latest, dt { display: flex; align-items: center; gap: 10px; }
.schedule-filter, .schedule-header, .schedule-actions { justify-content: space-between; flex-wrap: wrap; }
.schedule-filter { margin-bottom: 16px; }
.schedule-list { display: grid; grid-template-columns: minmax(0, 1fr); gap: var(--content-gap, 18px); }
.schedule-card { padding: var(--panel-pad, 20px); }
.schedule-card.pending { border-color: color-mix(in srgb, var(--warning) 52%, var(--border)); }
.schedule-title { min-width: 0; }
.schedule-title p { margin-top: 4px; }
.schedule-header + .alert { margin: 12px 0; }
.schedule-facts { display: grid; grid-template-columns: minmax(0, .85fr) minmax(0, 1.5fr) minmax(0, 1fr); gap: 14px; padding: 16px; margin: 15px 0; background: linear-gradient(115deg, var(--primary-soft), var(--surface-subtle) 65%); border-radius: var(--radius-sm, 12px); }
dt { gap: 6px; color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); }
dd { margin: 5px 0 0; font-weight: 600; font-size: calc(14px * var(--font-scale, 1)); font-variant-numeric: tabular-nums; }
.next-time { color: var(--primary-text); }
.latest { flex-wrap: wrap; }
.reason { display: block; white-space: pre-wrap; }
.stats { margin: 10px 0 14px; } .stats strong { color: var(--text); }
.schedule-actions, .entry { border-top: 1px solid var(--border); padding-top: 12px; }
.entry { display: grid; grid-template-columns: auto auto minmax(0, 1fr) auto auto; align-items: center; gap: 10px; }
.schedule-history { display: grid; gap: 12px; padding-top: 12px; }
.rotated { transform: rotate(180deg); }
.badge { white-space: normal; text-align: center; }
@media (max-width: 760px) {
  .schedule-facts { grid-template-columns: minmax(0, 1fr); }
  .entry { display: flex; flex-wrap: wrap; } .entry > div { width: 100%; }
}
</style>

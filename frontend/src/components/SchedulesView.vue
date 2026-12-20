<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { CalendarClock, ChevronDown, CircleAlert, Clock3, LoaderCircle, Pause, PencilLine, Play, Trash2 } from 'lucide-vue-next'
import type { Profile, Schedule, ScheduleResult } from '../types'
import { api } from '../api'
import { dateTime, errorMessage } from '../utils'
import ScheduleDialog from './ScheduleDialog.vue'
import ModalDialog from './ModalDialog.vue'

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
const resultMap = ref<Record<string, ScheduleResult[]>>({})
const resultLoading = ref<Record<string, boolean>>({})
const expanded = ref<string[]>([])
const scheduleCount = computed(() => schedules.value.length)
const closeDialog = () => { creating.value = false; editing.value = null; dialogSourceRunId.value = '' }
watch(() => props.sourceRunId, value => { if (value) { dialogSourceRunId.value = value; creating.value = true; emit('sourceConsumed') } }, { immediate: true })
const statusLabels: Record<ScheduleResult['status'], string> = { passed: '成功', failed: '失败', skipped_locked: '保险箱锁定，已跳过', skipped_offline: '服务离线，已跳过', skipped_busy: '已有任务，已跳过', cancelled: '已取消' }
const statusClass = (status: ScheduleResult['status']) => ['passed'].includes(status) ? 'success' : ['failed'].includes(status) ? 'error' : 'neutral'
let listGeneration = 0
let disposed = false
let deleting = false
let refreshing = false
let refreshQueued = false
async function load(silent = false) {
  if (refreshing) { refreshQueued = true; return }
  refreshing = true
  const own = ++listGeneration; if (!silent) loading.value = true; error.value = ''
  try { const result = await api.schedules(); if (disposed || own !== listGeneration) return; schedules.value = result }
  catch (e) { if (!disposed && own === listGeneration) error.value = errorMessage(e) }
  finally { refreshing = false; if (!disposed && own === listGeneration) loading.value = false; if (refreshQueued && !disposed) { refreshQueued = false; void load(true) } }
}
async function poll() {
  if (document.visibilityState !== 'visible' || deleting || busyId.value || editing.value || creating.value || deleteTarget.value) return
  await load(true)
  await Promise.all(expanded.value.map(async id => {
    try { const rows = await api.scheduleResults(id); if (!disposed && expanded.value.includes(id)) resultMap.value[id] = rows }
    catch { /* 下一次可见刷新再试，不打断正在查看的计划。 */ }
  }))
}
const historyRequest = new Map<string, number>()
let historyGeneration = 0
function isExpanded(id: string) { return expanded.value.includes(id) }
async function toggleHistory(schedule: Schedule) {
  if (isExpanded(schedule.id)) { expanded.value = expanded.value.filter(id => id !== schedule.id); return }
  expanded.value = [...expanded.value, schedule.id]
  if (resultMap.value[schedule.id]) return
  const id = schedule.id
  const own = ++historyGeneration
  historyRequest.set(id, own)
  resultLoading.value[id] = true
  try {
    const results = await api.scheduleResults(id)
    // 只写回已经展开并且仍是最新一次请求的结果；折叠或重新展开后的旧响应直接丢弃。
    if (!disposed && historyRequest.get(id) === own && expanded.value.includes(id)) resultMap.value[id] = results
  }
  catch (e) { if (!disposed && historyRequest.get(id) === own && expanded.value.includes(id)) error.value = errorMessage(e) }
  finally { if (!disposed && historyRequest.get(id) === own) resultLoading.value[id] = false }
}
function onSaved(schedule: Schedule) {
  const index = schedules.value.findIndex(item => item.id === schedule.id)
  if (index < 0) schedules.value = [schedule, ...schedules.value]; else schedules.value[index] = schedule
  creating.value = false; editing.value = null; dialogSourceRunId.value = ''
  emit('notify', schedule.enabled ? '定时计划已保存并启用。' : '定时计划已保存为暂停状态。')
}
async function setEnabled(schedule: Schedule, enabled: boolean) {
  if (busyId.value || deleting) return
  busyId.value = schedule.id; error.value = ''
  let changed = false
  try {
    if (enabled) {
      let estimate = '每次探活 1 次请求'
      if (schedule.kind === 'run' && schedule.config) {
        try { const preview = await api.preview(schedule.config); estimate = `每次最多 ${preview.worst_requests ?? preview.requests} 次请求尝试` }
        catch (e) { error.value = errorMessage(e); return }
      }
      if (!window.confirm(`启用「${schedule.name}」？${estimate}，每 ${schedule.interval_minutes} 分钟运行一次；锁定、离线或任务繁忙时会跳过且不补跑。持续运行可能产生服务商费用。`)) return
    }
    const updated = await api.updateSchedule(schedule.id, { enabled }); const index = schedules.value.findIndex(item => item.id === schedule.id); if (index >= 0) schedules.value[index] = updated; changed = true
  }
  catch (e) { error.value = errorMessage(e) }
  finally { busyId.value = '' }
  if (changed && resultMap.value[schedule.id]) {
    try { resultMap.value[schedule.id] = await api.scheduleResults(schedule.id) }
    catch { /* 主操作已完成；历史暂未刷新时保留原列表，下次可见刷新再试。 */ }
  }
}
function askDelete(schedule: Schedule) { deleteError.value = ''; deleteTarget.value = schedule }
async function removeSchedule() {
  const target = deleteTarget.value
  if (!target || deleteBusy.value || deleting) return
  deleteBusy.value = true; deleting = true; deleteError.value = ''
  try { await api.deleteSchedule(target.id); schedules.value = schedules.value.filter(item => item.id !== target.id); deleteTarget.value = null; emit('notify', '定时计划已删除，历史报告不会删除。') }
  catch (e) { deleteError.value = errorMessage(e) }
  finally { deleteBusy.value = false; deleting = false }
}
function onDeleteClose() { if (!deleteBusy.value) deleteTarget.value = null }
let pollTimer: ReturnType<typeof setInterval> | undefined
function onVisibility() { if (document.visibilityState === 'visible') void poll() }
onMounted(() => { void load(); void poll(); pollTimer = setInterval(() => { void poll() }, 5000); document.addEventListener('visibilitychange', onVisibility) })
onBeforeUnmount(() => { disposed = true; listGeneration++; clearInterval(pollTimer); document.removeEventListener('visibilitychange', onVisibility) })
</script>

<template>
  <section class="view">
    <header class="page-heading"><div><span class="eyebrow">SCHEDULED TESTS</span><h1>定时测试</h1><p>创建固定间隔的模型探活或整份重测计划；默认暂停，启用前确认请求量与频率。</p></div><button class="button primary" @click="creating = true">新建计划</button></header>
    <div class="history-stats"><div><span class="small-icon"><CalendarClock :size="18" /></span><span><strong>{{ scheduleCount }}</strong> 个计划</span></div><div><span class="status-dot" /><span><strong>{{ schedules.filter(item => item.enabled).length }}</strong> 个已启用</span></div><span class="muted small push-right">时间均按本地时区显示</span></div>
    <div v-if="error" class="alert error" role="alert"><CircleAlert :size="17" />{{ error }}<button class="text-button push-right" :disabled="loading" @click="load()">重试</button></div>
    <section class="panel">
      <div v-if="loading && !schedules.length" class="empty-state"><LoaderCircle :size="25" class="spin" /><p>正在读取定时计划…</p></div>
      <div v-else-if="!schedules.length" class="empty-state"><span class="empty-icon"><Clock3 :size="28" /></span><h3>还没有定时计划</h3><p>创建计划后，默认会保持暂停；你可以之后再手动启用。</p><button class="button primary" @click="creating = true">创建第一个计划</button></div>
      <div v-else class="schedule-list">
        <article v-for="schedule in schedules" :key="schedule.id" class="panel schedule-card">
          <div class="schedule-main">
            <div class="schedule-title"><span class="small-icon"><CalendarClock :size="18" /></span><div><h2>{{ schedule.name }}</h2><p><span class="badge neutral">{{ schedule.kind === 'run' ? '整份重测' : '定时探活' }}</span><span class="badge" :class="schedule.enabled ? 'success' : 'neutral'">{{ schedule.enabled ? '已启用' : '已暂停' }}</span></p></div></div>
            <div class="schedule-facts"><span>间隔 <strong>{{ schedule.interval_minutes }} 分钟</strong></span><span>保留历史 <strong>{{ schedule.max_results }} 条</strong></span><span v-if="schedule.kind === 'run'">来源报告 <button class="text-button mono" @click="emit('openRun', schedule.source_run_id || '')">{{ schedule.source_run_id || '未记录' }}</button></span><span v-else>探活模型 <strong class="mono">{{ schedule.model || '未记录' }}</strong></span><span v-if="schedule.kind === 'probe'">密钥 <strong>{{ props.profiles.find(profile => profile.id === schedule.profile_id)?.name || '已移除' }}</strong></span><span>下次运行 <strong>{{ schedule.next_run_at ? dateTime(schedule.next_run_at) : '未安排' }}</strong></span><span>上次运行 <strong>{{ schedule.last_run_at ? dateTime(schedule.last_run_at) : '暂无' }}</strong></span><span v-if="schedule.last_status">上次结果 <strong>{{ statusLabels[schedule.last_status] }}</strong></span></div>
            <div class="schedule-actions"><button class="button small-button" :disabled="busyId === schedule.id" :aria-label="schedule.enabled ? '暂停计划' : '启用计划'" @click="setEnabled(schedule, !schedule.enabled)"><LoaderCircle v-if="busyId === schedule.id" :size="14" class="spin" /><Pause v-else-if="schedule.enabled" :size="14" /><Play v-else :size="14" />{{ schedule.enabled ? '暂停' : '启用' }}</button><button class="button small-button" :disabled="busyId === schedule.id" @click="editing = schedule"><PencilLine :size="14" />编辑</button><button class="button small-button danger-outline" :disabled="busyId === schedule.id" @click="askDelete(schedule)"><Trash2 :size="14" />删除</button></div>
          </div>
          <div class="schedule-history-head"><button class="text-button" :aria-expanded="isExpanded(schedule.id)" @click="toggleHistory(schedule)"><ChevronDown :size="15" :class="{ rotated: isExpanded(schedule.id) }" />{{ isExpanded(schedule.id) ? '收起运行历史' : '查看运行历史' }}</button><span class="small muted">{{ (resultMap[schedule.id] || schedule.history || []).length }} 条</span></div>
          <div v-if="isExpanded(schedule.id)" class="schedule-history"><div v-if="resultLoading[schedule.id]" class="small muted"><LoaderCircle :size="14" class="spin" />正在读取历史…</div><div v-else-if="(resultMap[schedule.id] || schedule.history || []).length" class="table-wrap"><table><thead><tr><th>时间</th><th>结果</th><th>说明</th><th>耗时</th><th>报告</th></tr></thead><tbody><tr v-for="(item, index) in (resultMap[schedule.id] || schedule.history || [])" :key="item.id || `${item.at}-${index}`"><td>{{ dateTime(item.at) }}</td><td><span class="badge" :class="statusClass(item.status)">{{ statusLabels[item.status] }}</span></td><td class="break-word">{{ item.error || item.reason || '—' }}</td><td class="mono">{{ item.total_ms == null ? '—' : `${Math.round(item.total_ms)} ms` }}</td><td><button v-if="item.run_id" class="text-button mono" @click="emit('openRun', item.run_id)">{{ item.run_id.slice(0, 10) }}</button><span v-else>—</span></td></tr></tbody></table></div><p v-else class="small muted">暂无运行历史。</p></div>
        </article>
      </div>
    </section>
    <p class="page-footnote">计划采用固定间隔，不使用 cron。保险箱锁定、服务离线或任务繁忙时会跳过该次，不补跑；浏览器关闭时仅在本地服务仍运行且已解锁时执行。删除计划不会删除已经生成的报告。</p>
    <ScheduleDialog v-if="creating || editing" :profiles="props.profiles" :schedule="editing" :source-run-id="dialogSourceRunId" @close="closeDialog" @saved="onSaved" />
    <ModalDialog v-if="deleteTarget" title="删除这个定时计划？" :busy="deleteBusy" @close="onDeleteClose"><p>将删除计划「<strong>{{ deleteTarget.name }}</strong>」及其计划设置。</p><p class="muted">已生成的报告与运行历史不会删除。</p><div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div><template #footer><button class="button" :disabled="deleteBusy" @click="onDeleteClose">取消</button><button class="button danger" :disabled="deleteBusy" @click="removeSchedule"><LoaderCircle v-if="deleteBusy" :size="16" class="spin" />确认删除计划</button></template></ModalDialog>
  </section>
</template>

<style scoped>
.schedule-list { display: grid; gap: 12px; padding: 16px; }
.schedule-card { padding: 16px; }
.schedule-main { display: grid; grid-template-columns: minmax(180px, .8fr) minmax(0, 2fr) auto; gap: 16px; align-items: start; }
.schedule-title { display: flex; gap: 10px; align-items: flex-start; }
.schedule-title h2 { overflow-wrap: anywhere; }
.schedule-title p { display: flex; gap: 6px; margin-top: 7px; flex-wrap: wrap; }
.schedule-facts { display: flex; flex-wrap: wrap; gap: 8px 18px; font-size: calc(12px * var(--font-scale, 1)); }
.schedule-facts > span { min-width: 150px; overflow-wrap: anywhere; }
.schedule-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.schedule-history-head { display: flex; justify-content: space-between; align-items: center; border-top: 1px solid var(--border); margin-top: 14px; padding-top: 10px; }
.schedule-history { padding-top: 10px; }
.rotated { transform: rotate(180deg); }
@media (max-width: 900px) { .schedule-main { grid-template-columns: 1fr; } .schedule-actions { justify-content: flex-start; } }
</style>

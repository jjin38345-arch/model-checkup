<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Clock3, LoaderCircle, ShieldCheck } from 'lucide-vue-next'
import type { Profile, Schedule, ScheduleCreate, ScheduleKind, SchedulePatch, SchedulePreview } from '../types'
import { api, newRequestId } from '../api'
import { errorMessage } from '../utils'
import { needsScheduleConfirmation, scheduleRequestIds } from '../schedule'
import ModalDialog from './ModalDialog.vue'
import ModelCombobox from './ModelCombobox.vue'
import ScheduleCostConfirmation from './ScheduleCostConfirmation.vue'

const props = withDefaults(defineProps<{
  profiles?: Profile[]
  schedule?: Schedule | null
  sourceRunId?: string
}>(), { profiles: () => [], schedule: null, sourceRunId: '' })
const emit = defineEmits<{ close: []; saved: [schedule: Schedule] }>()
const editing = computed(() => !!props.schedule)
const name = ref('')
const kind = ref<ScheduleKind>('probe')
const interval = ref<number | ''>(60)
const maxResults = ref<number | ''>(50)
const enabled = ref(false)
const profileId = ref('')
const model = ref('')
const busy = ref(false)
const error = ref('')
const costPreview = ref<SchedulePreview | null>(null)
const pendingBody = ref<ScheduleCreate | SchedulePatch | null>(null)
const profileModels = computed(() => currentProfile.value?.model_cache?.models || [])
const effortCount = computed(() => { const config = props.schedule?.config; return config ? config.models.length * config.case_ids.length * config.repeats : 0 })
const previewRequired = computed(() => enabled.value && (!props.schedule?.enabled || interval.value !== props.schedule.interval_minutes))
const currentProfile = computed(() => props.profiles.find(profile => profile.id === profileId.value))
const sourceId = computed(() => props.sourceRunId || props.schedule?.source_run_id || '')
let createId: ReturnType<typeof scheduleRequestIds> | undefined
function reset() {
  const schedule = props.schedule
  createId = schedule ? undefined : scheduleRequestIds(newRequestId)
  name.value = schedule?.name || (props.sourceRunId ? '整份重测计划' : '定时探活计划')
  kind.value = schedule?.kind || (props.sourceRunId ? 'run' : 'probe')
  interval.value = schedule?.interval_minutes || 60
  maxResults.value = schedule?.max_results || 50
  enabled.value = schedule?.enabled || false
  profileId.value = schedule?.profile_id || props.profiles[0]?.id || ''
  model.value = schedule?.model || props.profiles[0]?.model_cache?.models[0] || ''
  costPreview.value = null; pendingBody.value = null
  error.value = ''
}
watch([() => props.schedule, () => props.sourceRunId], reset, { immediate: true })
// 连接列表可能比弹窗晚到；只补全空选项，不能覆盖已输入的计划或正在核对的预览。
watch(() => props.profiles, profiles => {
  if (!editing.value && !profileId.value && !busy.value && !costPreview.value && profiles[0]) profileId.value = profiles[0].id
})
watch(profileId, (value, old) => { if (value !== old && !editing.value) model.value = props.profiles.find(profile => profile.id === value)?.model_cache?.models[0] || '' })
function validNumber(value: number | '', min: number, max: number): value is number {
  return typeof value === 'number' && Number.isInteger(value) && value >= min && value <= max
}
function patchBody(): SchedulePatch {
  const result: SchedulePatch = {}
  const schedule = props.schedule
  const nextName = name.value.trim()
  if (!schedule || nextName !== schedule.name) result.name = nextName
  if (!schedule || interval.value !== schedule.interval_minutes) result.interval_minutes = interval.value as number
  if (!schedule || enabled.value !== schedule.enabled) result.enabled = enabled.value
  if (!schedule || maxResults.value !== schedule.max_results) result.max_results = maxResults.value as number
  return result
}
function createBody(): ScheduleCreate {
  const body: ScheduleCreate = { name: name.value.trim(), kind: kind.value, interval_minutes: interval.value as number, enabled: enabled.value, max_results: maxResults.value as number }
  if (kind.value === 'run') body.source_run_id = sourceId.value
  else { body.profile_id = profileId.value; body.model = model.value.trim() }
  return body
}
async function performSave(body: ScheduleCreate | SchedulePatch) {
  busy.value = true
  try {
    let result: Schedule
    if (props.schedule) result = await api.updateSchedule(props.schedule.id, body)
    else if ('kind' in body && createId) result = await api.createSchedule({ ...body, request_id: createId(body) })
    else throw new Error('计划配置已变化，请重新打开新建计划。')
    emit('saved', result); emit('close')
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
async function save() {
  if (busy.value || costPreview.value) return
  error.value = ''
  const nextName = name.value.trim()
  if (!nextName) { error.value = '请填写计划名称。'; return }
  if (nextName.length > 80) { error.value = '计划名称不能超过 80 个字符。'; return }
  if (!validNumber(interval.value, 5, 10080)) { error.value = '间隔必须是 5 到 10080 分钟之间的整数。'; return }
  if (!validNumber(maxResults.value, 1, 200)) { error.value = '历史保留条数必须是 1 到 200 之间的整数。'; return }
  if (kind.value === 'run' && !sourceId.value && !props.schedule?.config) { error.value = '整份重测计划需要来源报告。'; return }
  if (kind.value === 'probe' && (!profileId.value || !model.value.trim())) { error.value = '定时探活需要选择连接并填写模型。'; return }
  const creation = editing.value ? null : createBody()
  const body = creation ?? patchBody()
  // 没有改动时直接关闭，避免向后端提交空更新而出现“没有可更新的计划设置”。
  if (editing.value && !Object.keys(body).length) { emit('close'); return }
  const needsConfirmation = needsScheduleConfirmation(props.schedule, body)
  if (!needsConfirmation) { await performSave(body); return }
  busy.value = true
  try {
    if (creation) {
      const preview = await api.previewScheduleCreate(creation)
      createId?.(creation, preview.confirmation)
      costPreview.value = preview
    } else if (props.schedule) {
      costPreview.value = await api.previewScheduleUpdate(props.schedule.id, body)
    } else return
    pendingBody.value = body
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
async function confirmEnable() {
  if (busy.value || !pendingBody.value || !costPreview.value) return
  const body = pendingBody.value
  body.confirmation = { ...costPreview.value.confirmation, accepted: true }
  costPreview.value = null; pendingBody.value = null
  await performSave(body)
}
function cancelPreview() { costPreview.value = null; pendingBody.value = null }
</script>

<template>
  <ScheduleCostConfirmation v-if="costPreview" :preview="costPreview" :name="name.trim()" :busy="busy" @confirm="confirmEnable" @cancel="cancelPreview" />
  <ModalDialog v-else :title="editing ? '编辑定时计划' : '新建定时计划'" :busy="busy" wide @close="emit('close')">
    <form id="schedule-form" class="stack-form schedule-form" @submit.prevent="save">
      <div v-if="schedule?.needs_confirmation" class="alert warning">{{ schedule.confirmation_reason || '计划已暂停。重新启用前，请核对最新配置和费用。' }}</div>
      <label for="schedule-name">计划名称</label>
      <input id="schedule-name" v-model="name" maxlength="80" placeholder="例如：每日模型探活" :disabled="busy" required autofocus />
      <div class="schedule-grid">
        <div>
          <label for="schedule-kind">计划类型</label>
          <select id="schedule-kind" v-model="kind" :disabled="busy || editing || !!sourceId"><option value="probe">定时探活</option><option value="run" :disabled="!sourceId && !editing">整份重测（请从报告页「设为定时测试」创建）</option></select>
        </div>
        <div>
          <label for="schedule-interval">间隔分钟</label>
          <input id="schedule-interval" v-model.number="interval" type="number" min="5" max="10080" step="1" :disabled="busy" required />
        </div>
      </div>
      <p class="field-hint">固定间隔 5–10080 分钟；使用浏览器本地时间显示下一次运行。</p>
      <div>
        <label for="schedule-max-results">保留最近多少次运行记录</label>
        <input id="schedule-max-results" v-model.number="maxResults" type="number" min="1" max="200" step="1" :disabled="busy" required />
        <p class="field-hint">仅限制执行历史条数，不限制每次测试的请求量。旧历史会从计划中移除，已生成的报告不会删除。</p>
      </div>
      <section v-if="kind === 'run'" class="schedule-source"><strong>来源报告</strong><span class="mono">{{ sourceId || '使用已保存的计划配置' }}</span><p class="field-hint">使用创建时保存的测试配置，每次生成独立报告。条件变化会暂停待确认，不自动提高输出额度。</p></section>
      <template v-else>
        <label for="schedule-profile">探活连接</label>
        <select id="schedule-profile" v-model="profileId" :disabled="busy || editing"><option value="" disabled>选择连接</option><option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }} · {{ profile.protocol }}</option></select>
        <label for="schedule-model">探活模型</label>
        <ModelCombobox v-model="model" :options="profileModels" list-id="schedule-model" :disabled="busy || editing" :allow-typing="!editing" />
        <p v-if="editing" class="field-hint">探活连接和模型在计划创建后不可修改；如需更换，请新建一个计划并归档旧计划。</p>
        <p v-else-if="currentProfile && !currentProfile.model_cache" class="field-hint">该连接尚未获取模型列表，可以直接填写模型 ID。</p>
      </template>
      <label class="switch-label schedule-enabled"><input v-model="enabled" type="checkbox" :disabled="busy" /><span><strong>{{ enabled ? (editing ? '保存后启用' : '创建后启用') : '暂停（默认）' }}</strong><small>{{ enabled ? `每 ${interval || '—'} 分钟运行一次；锁定、离线或服务关闭时会跳过且不补跑。` : '默认暂停，不会自动发起请求。' }}</small></span></label>
      <div v-if="enabled" class="alert warning"><ShieldCheck :size="17" /><span v-if="kind === 'probe'">每次探活 1 次请求（最多 256 输出 tokens），持续运行可能产生服务商费用。</span><span v-else-if="effortCount">每次按该计划保存的配置重新运行 {{ effortCount }} 个任务，产生新请求和费用；启用或更改频率前会显示预览。</span><span v-else>每次会按来源报告配置重新运行全部任务并产生费用。</span></div>
      <div v-if="error" class="alert error" role="alert"><Clock3 :size="17" /><span>{{ error }}</span></div>
    </form>
    <template #footer><button class="button" :disabled="busy" @click="emit('close')">取消</button><button form="schedule-form" type="submit" class="button primary" :disabled="busy"><LoaderCircle v-if="busy" :size="16" class="spin" />{{ previewRequired ? '预览请求与费用' : (editing ? '保存计划' : '创建暂停计划') }}</button></template>
  </ModalDialog>
</template>

<style scoped>
.schedule-form { gap: 12px; overflow-wrap: anywhere; }
.schedule-grid > div { min-width: 0; }
.schedule-enabled { background: var(--surface-subtle); border-radius: var(--radius-sm, 10px); }
.schedule-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.schedule-source { display: grid; gap: 4px; padding: 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-subtle); }
.schedule-source .mono { overflow-wrap: anywhere; }
.schedule-enabled { display: flex; align-items: flex-start; gap: 9px; padding: 12px; }
.schedule-enabled input { margin-top: 4px; }
.schedule-enabled span { display: grid; gap: 2px; }
.schedule-enabled small { color: var(--muted); line-height: 1.5; }
@media (max-width: 620px) { .schedule-grid { grid-template-columns: 1fr; } }
</style>

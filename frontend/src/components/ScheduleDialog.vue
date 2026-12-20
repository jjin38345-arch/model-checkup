<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Check, ChevronDown, Clock3, LoaderCircle, ShieldCheck } from 'lucide-vue-next'
import type { Profile, Schedule, ScheduleCreate, ScheduleKind, SchedulePatch } from '../types'
import { api } from '../api'
import { errorMessage } from '../utils'
import ModalDialog from './ModalDialog.vue'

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
const profileModels = computed(() => currentProfile.value?.model_cache?.models || [])
const listOpen = ref(false)
const typing = ref(false)
const combo = ref<HTMLElement>()
const shownModels = computed(() => {
  const q = model.value.trim().toLowerCase()
  return typing.value && q ? profileModels.value.filter(item => item.toLowerCase().includes(q)) : profileModels.value
})
function openList() { if (!busy.value && !editing.value) { typing.value = false; listOpen.value = true } }
function onType() { typing.value = true; listOpen.value = true }
function pickModel(item: string) { model.value = item; listOpen.value = false; typing.value = false }
function onFocusOut(event: FocusEvent) { if (!combo.value?.contains(event.relatedTarget as Node)) listOpen.value = false }
const effortCount = computed(() => { const config = props.schedule?.config; return config ? config.models.length * config.case_ids.length * config.repeats : 0 })
const currentProfile = computed(() => props.profiles.find(profile => profile.id === profileId.value))
const sourceId = computed(() => props.sourceRunId || props.schedule?.source_run_id || '')
function reset() {
  const schedule = props.schedule
  name.value = schedule?.name || (props.sourceRunId ? '整份重测计划' : '定时探活计划')
  kind.value = schedule?.kind || (props.sourceRunId ? 'run' : 'probe')
  interval.value = schedule?.interval_minutes || 60
  maxResults.value = schedule?.max_results || 50
  enabled.value = schedule?.enabled || false
  profileId.value = schedule?.profile_id || props.profiles[0]?.id || ''
  model.value = schedule?.model || props.profiles[0]?.model_cache?.models[0] || ''
  error.value = ''
}
watch(() => [props.schedule, props.sourceRunId, props.profiles], reset, { immediate: true, deep: true })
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
async function save() {
  if (busy.value) return
  error.value = ''
  const nextName = name.value.trim()
  if (!nextName) { error.value = '请填写计划名称。'; return }
  if (nextName.length > 80) { error.value = '计划名称不能超过 80 个字符。'; return }
  if (!validNumber(interval.value, 5, 10080)) { error.value = '间隔必须是 5 到 10080 分钟之间的整数。'; return }
  if (!validNumber(maxResults.value, 1, 200)) { error.value = '历史保留条数必须是 1 到 200 之间的整数。'; return }
  if (kind.value === 'run' && !sourceId.value) { error.value = '整份重测计划需要来源报告。'; return }
  if (kind.value === 'probe' && (!profileId.value || !model.value.trim())) { error.value = '定时探活需要选择密钥并填写模型。'; return }
  const patch = editing.value ? patchBody() : null
  // 没有改动时直接关闭，避免向后端提交空更新而出现“没有可更新的计划设置”。
  if (patch && !Object.keys(patch).length) { emit('close'); return }
  busy.value = true
  try {
    const result = editing.value ? await api.updateSchedule(props.schedule!.id, patch!) : await api.createSchedule(createBody())
    emit('saved', result); emit('close')
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <ModalDialog :title="editing ? '编辑定时计划' : '新建定时计划'" :busy="busy" wide @close="emit('close')">
    <form id="schedule-form" class="stack-form schedule-form" @submit.prevent="save">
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
      <section v-if="kind === 'run'" class="schedule-source"><strong>来源报告</strong><span class="mono">{{ sourceId }}</span><p class="field-hint">每次运行会复制当前题库、指纹库和密钥配置；来源报告会保留。</p></section>
      <template v-else>
        <label for="schedule-profile">探活密钥</label>
        <select id="schedule-profile" v-model="profileId" :disabled="busy || editing"><option value="" disabled>选择一把密钥</option><option v-for="profile in profiles" :key="profile.id" :value="profile.id">{{ profile.name }} · {{ profile.protocol }}</option></select>
        <label for="schedule-model">探活模型</label>
        <div ref="combo" class="model-combo schedule-model-combo" @focusout="onFocusOut">
          <input id="schedule-model" v-model="model" class="mono" autocomplete="off" spellcheck="false" placeholder="从列表选择，或直接输入模型名" role="combobox" :aria-expanded="listOpen" :disabled="busy || editing" @click="openList" @input="onType" @keydown.esc="listOpen = false" />
          <button type="button" class="combo-toggle" tabindex="-1" aria-label="展开模型列表" :disabled="busy || editing" @mousedown.prevent @click="listOpen ? (listOpen = false) : openList()"><ChevronDown :size="16" /></button>
          <ul v-if="listOpen && shownModels.length" class="combo-list" role="listbox">
            <li v-for="item in shownModels" :key="item" role="option" :aria-selected="item === model" tabindex="-1" :class="{ selected: item === model }" @mousedown.prevent @click="pickModel(item)"><span class="mono">{{ item }}</span><Check v-if="item === model" :size="14" /></li>
          </ul>
        </div>
        <p v-if="editing" class="field-hint">探活密钥和模型在计划创建后不可修改；如需更换，请新建一个计划并删除旧计划。</p>
        <p v-else-if="currentProfile && !currentProfile.model_cache" class="field-hint">该密钥尚未获取模型列表，可以直接填写模型 ID。</p>
      </template>
      <label class="switch-label schedule-enabled"><input v-model="enabled" type="checkbox" :disabled="busy" /><span><strong>{{ enabled ? (editing ? '保存后启用' : '创建后启用') : '暂停（默认）' }}</strong><small>{{ enabled ? `每 ${interval || '—'} 分钟运行一次；锁定、离线或服务关闭时会跳过且不补跑。` : '默认暂停，不会自动发起请求。' }}</small></span></label>
      <div v-if="enabled" class="alert warning"><ShieldCheck :size="17" /><span v-if="kind === 'probe'">每次探活 1 次请求（最多 256 输出 tokens），持续运行可能产生服务商费用。</span><span v-else-if="effortCount">每次按该计划保存的配置重新运行 {{ effortCount }} 个任务，产生新请求和费用；具体数量请在对应报告点击「整份重测」查看预估。</span><span v-else>每次会按来源报告配置重新运行全部任务并产生费用。</span></div>
      <div v-if="error" class="alert error" role="alert"><Clock3 :size="17" /><span>{{ error }}</span></div>
    </form>
    <template #footer><button class="button" :disabled="busy" @click="emit('close')">取消</button><button form="schedule-form" type="submit" class="button primary" :disabled="busy"><LoaderCircle v-if="busy" :size="16" class="spin" />{{ editing ? '保存计划' : (enabled ? '确认创建并启用' : '创建暂停计划') }}</button></template>
  </ModalDialog>
</template>

<style scoped>
.schedule-form { gap: 12px; }
.model-combo { position: relative; flex: 1; min-width: 0; }
.model-combo input { width: 100%; padding-right: 34px; }
.combo-toggle { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); display: inline-flex; padding: 4px; border: 0; background: transparent; color: var(--muted); cursor: pointer; }
.combo-list { position: absolute; z-index: 30; left: 0; right: 0; top: calc(100% + 4px); max-height: 260px; overflow-y: auto; margin: 0; padding: 4px; list-style: none; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); box-shadow: 0 10px 28px rgb(0 0 0 / .14); }
.combo-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 10px; border-radius: 6px; cursor: pointer; font-size: calc(13px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.combo-list li:hover, .combo-list li.selected { background: var(--primary-soft); color: var(--primary-text); }
.schedule-model-combo { width: 100%; }
.schedule-grid { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); gap: 12px; }
.schedule-source { display: grid; gap: 4px; padding: 12px; border: 1px solid var(--border); border-radius: 8px; background: var(--surface-subtle); }
.schedule-source .mono { overflow-wrap: anywhere; }
.schedule-enabled { display: flex; align-items: flex-start; gap: 9px; padding: 10px 0 2px; }
.schedule-enabled input { margin-top: 4px; }
.schedule-enabled span { display: grid; gap: 2px; }
.schedule-enabled small { color: var(--muted); line-height: 1.5; }
@media (max-width: 620px) { .schedule-grid { grid-template-columns: 1fr; } }
</style>

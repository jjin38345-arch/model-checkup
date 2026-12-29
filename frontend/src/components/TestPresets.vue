<script setup lang="ts">
import { computed, nextTick, onScopeDispose, ref } from 'vue'
import { Bookmark, LoaderCircle, PencilLine, Save, Trash2 } from 'lucide-vue-next'
import { api } from '../api'
import type { Profile, RunConfig, TestPreset } from '../types'
import { presetConfig, PELICAN } from '../useRunDraft'
import { dateTime, errorMessage, number } from '../utils'
import ModalDialog from './ModalDialog.vue'

const props = defineProps<{ config: RunConfig; profiles: Profile[]; disabledReason: string; disabled: boolean }>()
const emit = defineEmits<{ apply: [preset: TestPreset]; notify: [message: string] }>()
type Mode = 'list' | 'save' | 'rename' | 'delete'
const titles = { list: '测试方案', save: '保存当前方案', rename: '重命名方案', delete: '删除方案' }
const presets = ref<TestPreset[]>([])
const mode = ref<Mode | null>(null)
const target = ref<TestPreset | null>(null)
const nameInput = ref<HTMLInputElement>()
const name = ref('')
const loading = ref(false)
const saving = ref(false)
const error = ref('')
const cleanName = computed(() => name.value.trim())
const nameLength = computed(() => [...cleanName.value].length)
const hasControl = computed(() => /[\p{Cc}\p{Cf}]/u.test(cleanName.value))
const invalidName = computed(() => !nameLength.value || nameLength.value > 40 || hasControl.value)
const maxPresets = 20
const saveBlocked = computed(() => presets.value.length >= maxPresets || !!props.disabledReason)
const profileName = (id: string) => props.profiles.find(p => p.id === id)?.name ?? '连接已失效'
let request = 0

async function open(next: Mode, item: TestPreset | null = null) {
  if (saving.value || props.disabled) return
  mode.value = next; target.value = item
  name.value = item?.name ?? ''; error.value = ''
  await nextTick()
  nameInput.value?.focus?.()
  nameInput.value?.select?.()
}
async function load() {
  if (props.disabled || saving.value) return
  const id = ++request
  loading.value = true; error.value = ''; mode.value = 'list'
  try {
    const rows = await api.presets()
    if (id === request) presets.value = rows
  } catch (e) {
    if (id === request) error.value = errorMessage(e)
  } finally { if (id === request) loading.value = false }
}
function close() {
  if (saving.value) return
  request++; loading.value = false; mode.value = null; target.value = null; name.value = ''; error.value = ''
}
function apply(item: TestPreset) {
  if (saving.value || props.disabled) return
  close()
  emit('apply', item)
}
async function submit() {
  const action = mode.value
  const item = target.value
  if (!action || action === 'list' || saving.value || props.disabled) return
  if (action === 'save' ? saveBlocked.value : !item) return
  if (action !== 'delete' && invalidName.value) { error.value = '请输入 1–40 个字符的方案名称，不含控制字符。'; return }
  const id = ++request
  saving.value = true; error.value = ''
  try {
    if (action === 'delete' && item) {
      await api.deletePreset(item.id)
      if (request !== id) return
      presets.value = presets.value.filter(p => p.id !== item.id)
      emit('notify', '已删除方案，现有报告不受影响。')
    } else {
      const saved = action === 'rename' && item
        ? await api.renamePreset(item.id, cleanName.value)
        : await api.savePreset(cleanName.value, presetConfig(props.config))
      if (request !== id) return
      presets.value = [saved, ...presets.value.filter(p => p.id !== saved.id)]
      emit('notify', action === 'rename' ? '已更新方案名称。' : '方案已保存在本机。')
    }
    mode.value = action === 'save' ? null : 'list'
    target.value = null; name.value = ''
  } catch (e) { if (request === id) error.value = errorMessage(e) }
  finally { saving.value = false }
}
onScopeDispose(() => { request++ })
</script>

<template>
  <div class="preset-actions button-row">
    <button type="button" class="button" :disabled="disabled" @click="load()"><Bookmark :size="16" />测试方案</button>
    <button type="button" class="button" :disabled="disabled || saveBlocked" :title="disabledReason || (saveBlocked ? '最多保存 20 个方案' : '保存本次组合')" @click="open('save')"><Save :size="16" />保存方案</button>
  </div>
  <ModalDialog v-if="mode" :title="titles[mode]" :busy="saving" :wide="mode === 'list'" @close="close">
    <template v-if="mode === 'list'">
      <p class="muted modal-intro">套用会替换当前表单，不会获取模型或启动测试。只保存连接引用和测试参数，不保存密钥、回答、校验码或费用确认。</p>
      <div v-if="loading" class="loading-line"><LoaderCircle class="spin" :size="17" />正在读取方案…</div>
      <template v-else-if="!error">
        <div class="preset-count"><span>已保存 {{ presets.length }} / {{ maxPresets }}</span><span v-if="presets.length >= maxPresets">已达上限，请先删除旧方案。</span></div>
        <p v-if="!presets.length" class="inline-empty"><Bookmark :size="20" />还没有方案。选好模型和题目后，可保存这组配置。</p>
        <ul v-else class="preset-list">
          <li v-for="item in presets" :key="item.id">
            <div class="preset-meta">
              <strong>{{ item.name }}</strong>
              <span>{{ profileName(item.config.profile_id) }} · {{ item.config.models.join('、') }}</span>
              <span>{{ item.config.case_ids.length }} 题 × {{ item.config.repeats }} 次 · 并发 {{ item.config.concurrency }}<template v-if="item.config.judge"> · 有裁判</template><template v-if="item.config.case_ids.includes(PELICAN)"> · 鹈鹕 {{ number(item.config.case_output_limits?.[PELICAN] ?? 8192) }}</template></span>
              <time :datetime="item.updated_at">{{ dateTime(item.updated_at) }} 更新</time>
            </div>
            <div class="button-row">
              <button type="button" class="icon-button" :aria-label="`重命名方案：${item.name}`" title="重命名" @click="open('rename', item)"><PencilLine :size="16" /></button>
              <button type="button" class="icon-button" :aria-label="`删除方案：${item.name}`" title="删除" @click="open('delete', item)"><Trash2 :size="16" /></button>
              <button type="button" class="button" :aria-label="`套用方案：${item.name}`" @click="apply(item)">套用</button>
            </div>
          </li>
        </ul>
      </template>
    </template>
    <p v-else-if="mode === 'delete'" class="preset-delete">确定删除「{{ target?.name }}」？只删除该方案，不影响测试记录和当前表单。</p>
    <form v-else class="stack-form" @submit.prevent="submit">
      <label for="preset-name">方案名称</label>
      <input id="preset-name" ref="nameInput" v-model="name" autocomplete="off" required :disabled="saving" placeholder="例如：每周基础测试" aria-describedby="preset-help" />
      <p id="preset-help" class="field-hint">{{ nameLength }} / 40 个字符<span v-if="mode === 'save'"> · 保存 {{ config.models.length }} 个模型、{{ config.case_ids.length }} 道题和运行参数，不含密钥、校验码、报告来源或费用确认。</span></p>
      <p v-if="hasControl || nameLength > 40" class="field-hint name-error" role="alert">名称不能超过 40 个字符或含有控制字符。</p>
      <p v-if="mode === 'save' && disabledReason" class="field-hint">{{ disabledReason }}</p>
    </form>
    <div v-if="error" class="alert error" role="alert">{{ error }}<button v-if="mode === 'list'" class="text-button" @click="load()">重试</button></div>
    <template #footer>
      <button class="button" :disabled="saving" @click="mode === 'list' || mode === 'save' ? close() : open('list')">{{ mode === 'list' ? '关闭' : '取消' }}</button>
      <button v-if="mode === 'list'" class="button primary" :disabled="saveBlocked || loading || !!error" @click="open('save')">保存当前方案</button>
      <button v-else class="button" :class="mode === 'delete' ? 'danger-outline' : 'primary'" :disabled="saving || (mode !== 'delete' && invalidName) || (mode === 'save' && saveBlocked)" @click="submit">
        <LoaderCircle v-if="saving" class="spin" :size="16" />{{ mode === 'delete' ? '确认删除' : '保存' }}
      </button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.preset-actions { flex-wrap: wrap; }
.name-error { color: var(--danger); }
.preset-count, .preset-list li { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; }
.preset-list { margin: 8px 0 0; padding: 0; list-style: none; }
.preset-list li { border-top: 1px solid var(--border); padding: 14px 0; }
.preset-meta { display: grid; gap: 3px; flex: 1 1 260px; min-width: 0; }
.preset-meta, .preset-delete { overflow-wrap: anywhere; }
.preset-count, .preset-meta :is(span, time) { color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); }
.preset-meta time { font-size: calc(11px * var(--font-scale, 1)); }
.preset-list .button-row { margin-left: auto; }
@media (max-width: 480px) { .preset-actions { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); width: 100%; } .preset-actions .button { padding-inline: 4px; white-space: normal; } }
</style>

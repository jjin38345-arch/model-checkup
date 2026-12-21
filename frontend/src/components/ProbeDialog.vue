<script setup lang="ts">
import { computed, nextTick, onMounted, ref } from 'vue'
import { Check, ChevronDown, Layers3, LoaderCircle, MessageSquare, Play, RotateCcw } from 'lucide-vue-next'
import type { Model, ProbeResult, Profile } from '../types'
import { api, CancelledError } from '../api'
import { dateTime, errorMessage, number } from '../utils'
import ModalDialog from './ModalDialog.vue'

// 测试连接（探活）：用这把密钥向所选模型发一条很短的消息，看接口能否连通、模型能否正常回复。
const props = defineProps<{ profile: Profile }>()
const emit = defineEmits<{ close: []; probed: [] }>()
const models = ref<Model[]>([])
const model = ref(props.profile.last_probe?.model ?? '')
const mode = ref<'normal' | 'custom'>('normal')
const customPrompt = ref('')
const loadingModels = ref(false)
const modelError = ref('')
const fetchedAt = ref(props.profile.model_cache?.fetched_at ?? '')
const running = ref(false)
let controller: AbortController | null = null
const result = ref<ProbeResult | null>(null)
const lines = ref<{ text: string; tone: string }[]>([])
const terminal = ref<HTMLElement>()
// 自制下拉：点开显示完整列表；只有在输入框里打字时才按输入内容筛选（浏览器自带 datalist 会按已填的值过滤，只剩一项）
const listOpen = ref(false)
const typing = ref(false)
const combo = ref<HTMLElement>()
const shown = computed(() => {
  const q = model.value.trim().toLowerCase()
  return typing.value && q ? models.value.filter(m => m.id.toLowerCase().includes(q)) : models.value
})
function openList() { if (!running.value) { typing.value = false; listOpen.value = true } }
function onType() { typing.value = true; listOpen.value = true }
function pick(id: string) { model.value = id; listOpen.value = false; typing.value = false }
function onFocusOut(event: FocusEvent) { if (!combo.value?.contains(event.relatedTarget as Node)) listOpen.value = false }
const prompt = computed(() => mode.value === 'custom' ? customPrompt.value.trim() : 'hi')
const canRun = computed(() => !running.value && !!model.value.trim() && !!prompt.value)
const protocols: Record<string, string> = { chat: 'Chat Completions', responses: 'Responses', messages: 'Messages' }

// 打开弹窗时优先用本地缓存的模型列表；只有点击「获取模型 / 重新获取」才联网更新。
function applyCache() {
  const cache = props.profile.model_cache
  models.value = (cache?.models ?? []).map(id => ({ id }))
  fetchedAt.value = cache?.fetched_at ?? ''
  if (!model.value && models.value.length) model.value = models.value[0]!.id
}
async function loadModels() {
  if (loadingModels.value) return
  loadingModels.value = true; modelError.value = ''
  try {
    const response = await api.refreshModels(props.profile.id)
    models.value = response.models
    fetchedAt.value = response.fetched_at ?? ''
    if (!model.value && models.value.length) model.value = models.value[0]!.id
    emit('probed')
  } catch (e) { modelError.value = `获取模型列表失败：${errorMessage(e)}（也可以直接手动填写模型名）` }
  finally { loadingModels.value = false }
}
async function log(text: string, tone = '') {
  lines.value.push({ text, tone })
  await nextTick(); terminal.value?.scrollTo({ top: terminal.value.scrollHeight })
}
async function run() {
  if (!canRun.value) return
  running.value = true; result.value = null; lines.value = []
  controller = new AbortController()
  await log(`开始测试密钥：${props.profile.name}`, 'info')
  await log(`调用协议：${protocols[props.profile.protocol] ?? props.profile.protocol}`)
  await log(`服务地址：${props.profile.base_url}`)
  await log(`使用模型：${model.value.trim()}`, 'accent')
  await log(`发送测试消息："${prompt.value}"`)
  try {
    const r = await api.probeProfile(props.profile.id, { model: model.value.trim(), prompt: prompt.value }, controller.signal)
    result.value = r
    const m = r.metrics ?? {}
    if (r.ok) {
      await log('已连接到 API', 'good')
      await log('响应：', 'warn')
      await log(r.text ? r.text + (r.truncated ? ' …（已截断）' : '') : '（模型返回了空内容）', 'good')
      await log(`首字 ${number(m.first_text_ms)} ms · 总耗时 ${number(m.total_ms)} ms · tokens ${number(m.input_tokens)} / ${number(m.output_tokens)}`, 'muted')
      await log('✓ 测试完成！', 'done')
    } else {
      await log(`✗ 请求失败：${r.error}`, 'bad')
      if (r.detail) await log(`上游返回：${r.detail}`, 'warn')
      if (r.diagnostic?.rejected_value) await log(`上游不支持的参数值：${r.diagnostic.rejected_value}${r.diagnostic.supported_values?.length ? `（支持：${r.diagnostic.supported_values.join('、')}）` : ''}`, 'warn')
      if (m.total_ms) await log(`耗时 ${number(m.total_ms)} ms`, 'muted')
    }
    emit('probed')
  } catch (e) {
    if (e instanceof CancelledError) await log('已取消测试', 'warn')
    else await log(`✗ 请求失败：${errorMessage(e)}`, 'bad')
  } finally { running.value = false; controller = null }
}
// 测活进行中也可以关闭弹窗：先中止本次请求，再退出，避免界面被卡住。
function closeDialog() {
  controller?.abort()
  emit('close')
}
onMounted(applyCache)
</script>

<template>
  <ModalDialog title="测试连接" @close="closeDialog">
    <div class="probe-card">
      <span class="probe-icon"><Play :size="20" /></span>
      <div><strong>{{ profile.name }}</strong><span class="small muted">{{ protocols[profile.protocol] ?? profile.protocol }} · <span class="mono">{{ profile.base_url }}</span></span></div>
      <span v-if="result" class="badge" :class="result.ok ? 'success' : 'error'">{{ result.ok ? '正常' : '失败' }}</span>
    </div>
    <form class="stack-form" @submit.prevent="run">
      <label for="probe-model">选择测试模型</label>
      <div class="input-action">
        <div ref="combo" class="model-combo" @focusout="onFocusOut">
          <input id="probe-model" v-model="model" class="mono" autocomplete="off" spellcheck="false" placeholder="从列表选择，或直接输入模型名" role="combobox" :aria-expanded="listOpen" :disabled="running" @click="openList" @input="onType" @keydown.esc="listOpen = false" />
          <button type="button" class="combo-toggle" tabindex="-1" aria-label="展开模型列表" :disabled="running" @mousedown.prevent @click="listOpen ? (listOpen = false) : openList()"><ChevronDown :size="16" /></button>
          <ul v-if="listOpen && (shown.length || loadingModels)" class="combo-list" role="listbox">
            <li v-if="loadingModels" class="muted">正在读取模型列表…</li>
            <li v-for="item in shown" :key="item.id" role="option" :aria-selected="item.id === model" tabindex="-1" :class="{ selected: item.id === model }" @mousedown.prevent @click="pick(item.id)"><span class="mono">{{ item.id }}</span><Check v-if="item.id === model" :size="14" /></li>
          </ul>
        </div>
        <button type="button" class="button" :disabled="loadingModels || running" @click="loadModels"><LoaderCircle v-if="loadingModels" :size="15" class="spin" /><Layers3 v-else :size="15" />{{ models.length ? '重新获取' : '获取模型' }}</button>
      </div>
      <p v-if="fetchedAt" class="field-hint">上次获取：{{ dateTime(fetchedAt) }} · 已保存在本机</p>
      <p v-if="modelError" class="field-error">{{ modelError }}</p>
      <label for="probe-mode">测试模式</label>
      <select id="probe-mode" v-model="mode" :disabled="running"><option value="normal">常规请求（发送 "hi"）</option><option value="custom">自定义提示词</option></select>
      <textarea v-if="mode === 'custom'" v-model="customPrompt" rows="2" maxlength="2000" placeholder="输入要发送的内容" :disabled="running" />
    </form>
    <div ref="terminal" class="probe-terminal" role="log" aria-live="polite">
      <p v-if="!lines.length" class="line muted"><Play :size="13" /> 准备测试。点击「开始测试」按钮开始…</p>
      <p v-for="(line, index) in lines" :key="index" class="line" :class="line.tone">{{ line.text }}</p>
      <p v-if="running" class="line muted"><LoaderCircle :size="13" class="spin" /> 等待响应…</p>
    </div>
    <div class="probe-foot small muted"><span>只发一条消息，按服务规则计少量费用</span><span><MessageSquare :size="13" />提示词："{{ prompt || '—' }}"</span></div>
    <template #footer>
      <button type="button" class="button" @click="closeDialog">关闭</button>
      <button type="button" class="button primary" :disabled="!canRun" @click="run"><LoaderCircle v-if="running" :size="15" class="spin" /><RotateCcw v-else-if="lines.length" :size="15" /><Play v-else :size="15" />{{ running ? '测试中…' : lines.length ? '重试' : '开始测试' }}</button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.probe-card { display: flex; align-items: center; gap: 12px; padding: 12px 14px; margin-bottom: 14px; border: 1px solid var(--border); border-radius: 10px; background: var(--surface-subtle); }
.probe-card > div { display: grid; gap: 2px; min-width: 0; flex: 1; }
.probe-card .small { overflow-wrap: anywhere; }
.probe-icon { display: inline-flex; align-items: center; justify-content: center; width: 38px; height: 38px; border-radius: 9px; background: var(--primary); color: var(--on-primary); flex: 0 0 auto; }
.probe-terminal { margin-top: 14px; min-height: 140px; max-height: 300px; overflow-y: auto; padding: 14px 16px; border-radius: 10px; background: #111827; color: #d1d5db; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: calc(12.5px * var(--font-scale, 1)); line-height: 1.75; }
.probe-terminal .line { display: flex; align-items: center; gap: 6px; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.probe-terminal .info { color: #60a5fa; }
.probe-terminal .accent { color: #22d3ee; }
.probe-terminal .good { color: #4ade80; }
.probe-terminal .warn { color: #fbbf24; }
.probe-terminal .bad { color: #f87171; }
.probe-terminal .muted { color: #9ca3af; }
.probe-terminal .done { color: #4ade80; margin-top: 8px; padding-top: 8px; border-top: 1px solid #374151; }
.model-combo { position: relative; flex: 1; min-width: 0; }
.model-combo input { width: 100%; padding-right: 34px; }
.combo-toggle { position: absolute; right: 6px; top: 50%; transform: translateY(-50%); display: inline-flex; padding: 4px; border: 0; background: transparent; color: var(--muted); cursor: pointer; }
.combo-list { position: absolute; z-index: 30; left: 0; right: 0; top: calc(100% + 4px); max-height: 260px; overflow-y: auto; margin: 0; padding: 4px; list-style: none; border: 1px solid var(--border); border-radius: 8px; background: var(--surface); box-shadow: 0 10px 28px rgb(0 0 0 / .14); }
.combo-list li { display: flex; align-items: center; justify-content: space-between; gap: 8px; padding: 7px 10px; border-radius: 6px; cursor: pointer; font-size: calc(13px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.combo-list li:hover, .combo-list li.selected { background: var(--primary-soft); color: var(--primary-text); }
.combo-list li.muted { cursor: default; color: var(--muted); background: transparent; }
.probe-foot { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.probe-foot span { display: inline-flex; align-items: center; gap: 4px; }
</style>

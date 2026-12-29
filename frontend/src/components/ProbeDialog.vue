<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Layers3, LoaderCircle, MessageSquare, Play, RotateCcw } from 'lucide-vue-next'
import type { Model, ProbeResult, Profile } from '../types'
import { api, CancelledError } from '../api'
import { dateTime, errorMessage, number } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ModelCombobox from './ModelCombobox.vue'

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
let disposed = false
const result = ref<ProbeResult | null>(null)
const lines = ref<{ text: string; tone: string }[]>([])
const terminal = ref<HTMLElement>()
const modelOptions = computed(() => models.value.map(item => item.id))
const prompt = computed(() => mode.value === 'custom' ? customPrompt.value.trim() : 'hi')
const canRun = computed(() => !running.value && !loadingModels.value && !!model.value.trim() && !!prompt.value)
const protocols: Record<string, string> = { chat: 'Chat Completions', responses: 'Responses', messages: 'Messages' }

// 打开弹窗时优先用本地缓存的模型列表；只有点击「获取模型 / 重新获取」才联网更新。
function applyCache() {
  const cache = props.profile.model_cache
  models.value = (cache?.models ?? []).map(id => ({ id }))
  fetchedAt.value = cache?.fetched_at ?? ''
  if (!model.value && models.value.length) model.value = models.value[0]!.id
}
async function loadModels() {
  if (loadingModels.value || running.value) return
  loadingModels.value = true; modelError.value = ''
  try {
    const response = await api.refreshModels(props.profile.id, props.profile.connection_version)
    if (disposed) return
    models.value = response.models
    fetchedAt.value = response.fetched_at ?? ''
    if (!model.value && models.value.length) model.value = models.value[0]!.id
    emit('probed')
  } catch (e) { modelError.value = `获取模型列表失败：${errorMessage(e)}（也可以直接手动填写模型名）` }
  finally { loadingModels.value = false }
}
async function log(text: string, tone = '') {
  if (disposed) return
  lines.value.push({ text, tone })
  await nextTick(); terminal.value?.scrollTo({ top: terminal.value.scrollHeight })
}
async function run() {
  if (!canRun.value) return
  running.value = true; result.value = null; lines.value = []
  controller = new AbortController()
  await log(`开始测试连接：${props.profile.name}`, 'info')
  await log(`调用协议：${protocols[props.profile.protocol] ?? props.profile.protocol}`)
  await log(`服务地址：${props.profile.base_url}`)
  await log(`使用模型：${model.value.trim()}`, 'accent')
  await log(`发送测试消息："${prompt.value}"`)
  try {
    const r = await api.probeProfile(props.profile.id, { model: model.value.trim(), prompt: prompt.value }, controller.signal, props.profile.connection_version)
    if (disposed) return
    result.value = r
    const m = r.metrics ?? {}
    if (r.ok) {
      await log('已连接到 API', 'good')
      await log('响应：', 'warn')
      await log(r.text ? r.text + (r.truncated ? ' …（探活仅显示前 2,000 个字符）' : '') : '（模型返回了空内容）', 'good')
      if (r.finish_reason) await log(`上游终止原因：${r.finish_reason}`, 'muted')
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
onBeforeUnmount(() => { disposed = true; controller?.abort(); customPrompt.value = ''; lines.value = []; result.value = null })
</script>

<template>
  <ModalDialog title="测试连接" @close="closeDialog">
    <div class="probe-card">
      <span class="probe-icon"><Play :size="20" /></span>
      <div><strong>{{ profile.name }}</strong><span class="small muted">{{ protocols[profile.protocol] ?? profile.protocol }} · <span class="mono">{{ profile.base_url }}</span></span></div>
      <span v-if="result" class="badge" :class="result.ok ? 'success' : 'error'">{{ result.ok ? '正常' : '失败' }}</span>
    </div>
    <p class="probe-note small">单次探活 · 最多 256 输出 tokens · 不重试。发送到此连接，可能产生费用。</p>
    <form class="stack-form" @submit.prevent>
      <label for="probe-model">选择测试模型</label>
      <div class="input-action">
        <ModelCombobox v-model="model" :options="modelOptions" list-id="probe-model" :disabled="running || loadingModels" />
        <button type="button" class="button" :disabled="loadingModels || running" @click="loadModels"><LoaderCircle v-if="loadingModels" :size="15" class="spin" /><Layers3 v-else :size="15" />{{ models.length ? '重新获取' : '获取模型' }}</button>
      </div>
      <p v-if="fetchedAt" class="field-hint">本机缓存 · {{ models.length }} 个模型 · 更新于 {{ dateTime(fetchedAt) }}</p>
      <p v-else class="field-hint">输入模型 ID，或主动获取此连接的模型列表。</p>
      <p v-if="modelError" class="field-error" role="alert">{{ modelError }}</p>
      <label for="probe-mode">测试模式</label>
      <select id="probe-mode" v-model="mode" :disabled="running"><option value="normal">常规请求（发送 "hi"）</option><option value="custom">自定义提示词</option></select>
      <textarea v-if="mode === 'custom'" v-model="customPrompt" aria-label="自定义探活提示词" rows="2" maxlength="2000" placeholder="输入要发送的内容" :disabled="running" />
    </form>
    <div ref="terminal" class="probe-terminal" role="log" aria-live="polite">
      <p v-if="!lines.length" class="line muted"><Play :size="13" /> 准备测试。点击「开始测试」按钮开始…</p>
      <p v-for="(line, index) in lines" :key="index" class="line" :class="line.tone">{{ line.text }}</p>
      <p v-if="running" class="line muted"><LoaderCircle :size="13" class="spin" /> 等待响应，单次上游超时 60 秒…</p>
    </div>
    <div class="probe-foot small muted"><span><MessageSquare :size="13" />{{ mode === 'normal' ? '发送 hi' : `自定义提示 · ${prompt.length} 字` }}</span><span v-if="running">关闭仅停止等待，服务商仍可能计费。</span></div>
    <template #footer>
      <button type="button" class="button" @click="closeDialog">{{ running ? '停止等待并关闭' : '关闭' }}</button>
      <button type="button" class="button primary" :disabled="!canRun" @click="run"><LoaderCircle v-if="running" :size="15" class="spin" /><RotateCcw v-else-if="lines.length" :size="15" /><Play v-else :size="15" />{{ running ? '测试中…' : lines.length ? '再次探活' : '开始测试' }}</button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.probe-card { display: flex; align-items: center; gap: 12px; padding: 12px 14px; margin-bottom: 14px; border: 1px solid var(--border); border-radius: 10px; background: linear-gradient(115deg, var(--primary-soft), var(--surface-subtle)); flex-wrap: wrap; }
.probe-card > div { display: grid; gap: 2px; min-width: 0; flex: 1; }
.probe-card .small, .probe-card strong { overflow-wrap: anywhere; }
.probe-note { line-height: 1.6; margin-bottom: 14px; color: var(--muted); }
@media (max-width: 560px) { .input-action { flex-wrap: wrap; } .input-action > :first-child { width: 100%; flex-basis: 100%; } .probe-card > div { flex-basis: 120px; } }
.probe-icon { display: inline-flex; align-items: center; justify-content: center; width: 38px; height: 38px; border-radius: 9px; background: var(--primary); color: var(--on-primary); flex: 0 0 auto; }
.probe-terminal { margin-top: 14px; min-height: 140px; max-height: 300px; overflow-y: auto; padding: 14px 16px; border-radius: 10px; border: 1px solid var(--border); background: var(--surface-subtle); color: var(--text); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: calc(12.5px * var(--font-scale, 1)); line-height: 1.75; }
.probe-terminal .line { display: flex; align-items: center; gap: 6px; margin: 0; white-space: pre-wrap; overflow-wrap: anywhere; }
.probe-terminal .info, .probe-terminal .accent { color: var(--primary-text); }
.probe-terminal .good, .probe-terminal .done { color: var(--success); }
.probe-terminal .warn { color: var(--warning); }
.probe-terminal .bad { color: var(--danger); }
.probe-terminal .done { margin-top: 8px; padding-top: 8px; border-top: 1px solid var(--border); }
.probe-foot { display: flex; justify-content: space-between; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
.probe-foot span { display: inline-flex; align-items: center; gap: 4px; }
</style>

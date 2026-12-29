<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { LoaderCircle, RotateCcw, Save } from 'lucide-vue-next'
import { api } from '../api'
import type { CaseEdit } from '../types'
import { errorMessage } from '../utils'
import ModalDialog from './ModalDialog.vue'

// 编辑客观题的题面和参考答案。改动只保存在本机，可随时恢复原题；已出的报告保留当时的题目。
const props = defineProps<{ caseId: string }>()
const emit = defineEmits<{ close: []; saved: [message: string] }>()
const info = ref<CaseEdit | null>(null)
const title = ref('')
const prompt = ref('')
const answer = ref('')
const model = ref('')
const effort = ref('')
const loading = ref(true)
const busy = ref(false)
const error = ref('')
const kind = computed(() => {
  const scorer = info.value?.scorer
  return scorer === 'effort_probe' ? 'probe' : scorer === 'number' || scorer === 'final_number' ? 'number' : scorer === 'text_exact' ? 'text' : 'json'
})
const hint = computed(() => ({
  probe: '只向这个型号发送检测请求，其他型号显示 N/A。上游拒绝这个思考强度值即判为疑似降智。',
  number: '填一个数字。判分时从回答里提取最终数字与它比较。',
  text: '填完整的标准文本。判分时要求回答与它完全一致（忽略首尾空白）。',
  json: info.value?.scorer === 'json_set' ? '填 JSON 数组。判分时不看顺序，元素要一一对应。' : '填 JSON（对象、数组、数字或文本都可以）。判分时比较结构和取值。',
})[kind.value])
const show = (value: unknown) => kind.value === 'json' || kind.value === 'probe' ? JSON.stringify(value, null, 2) : String(value ?? '')

function parsed(): unknown {
  if (kind.value === 'probe') {
    if (!model.value.trim() || !effort.value.trim()) throw new Error('适用型号和思考强度值都不能为空。')
    return { label: model.value.trim(), effort: effort.value.trim() }
  }
  const text = answer.value.trim()
  if (kind.value === 'number') {
    const value = Number(text)
    if (!text || !Number.isFinite(value)) throw new Error('参考答案必须是数字。')
    return value
  }
  if (kind.value === 'text') {
    if (!text) throw new Error('参考答案不能为空。')
    return text
  }
  try { return JSON.parse(text) } catch { throw new Error('参考答案不是有效的 JSON，请检查括号和引号。') }
}
function fill(value: CaseEdit) {
  info.value = value; title.value = value.title; prompt.value = value.prompt; answer.value = show(value.expected)
  const rule = (value.expected ?? {}) as { label?: string; effort?: string }
  model.value = rule.label ?? ''; effort.value = rule.effort ?? ''
}
async function load() {
  loading.value = true; error.value = ''
  try { fill(await api.caseEditor(props.caseId)) }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function save() {
  if (busy.value || !info.value) return
  error.value = ''
  let expected: unknown
  try { expected = parsed() } catch (e) { error.value = errorMessage(e); return }
  if (!title.value.trim()) { error.value = '标题不能为空。'; return }
  if (!prompt.value.trim()) { error.value = '题面不能为空。'; return }
  busy.value = true
  try { fill(await api.saveCaseEdit(props.caseId, { title: title.value.trim(), prompt: prompt.value, expected })); emit('saved', '已保存题目修改，下一次测试开始使用。') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
async function reset() {
  if (busy.value) return
  busy.value = true; error.value = ''
  try { fill(await api.resetCaseEdit(props.caseId)); emit('saved', '已恢复原题。') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <ModalDialog :title="info ? `编辑题目：${info.title}` : '编辑题目'" :busy="busy" wide @close="emit('close')">
    <div v-if="loading" class="loading-line"><LoaderCircle :size="18" class="spin" />正在读取题目…</div>
    <form v-else-if="info" class="case-editor stack-form" @submit.prevent="save">
      <p class="small muted">改动只保存在本机，下一次测试开始使用；已经出过的报告保留当时的题目和答案。<span v-if="info.edited" class="micro-tag">已修改</span></p>
      <label :for="`edit-title-${caseId}`">标题</label>
      <input :id="`edit-title-${caseId}`" v-model="title" maxlength="100" :disabled="busy" />
      <label :for="`edit-prompt-${caseId}`">题面<span class="small muted prompt-count">{{ prompt.length.toLocaleString('zh-CN') }} / 32,000</span></label>
      <textarea :id="`edit-prompt-${caseId}`" v-model="prompt" rows="9" maxlength="32000" :disabled="busy" />
      <template v-if="kind === 'probe'">
        <label :for="`edit-model-${caseId}`">适用型号</label>
        <input :id="`edit-model-${caseId}`" v-model="model" class="mono" spellcheck="false" placeholder="gpt-6.3-astra" :disabled="busy" />
        <label :for="`edit-effort-${caseId}`">发送的思考强度值</label>
        <input :id="`edit-effort-${caseId}`" v-model="effort" class="mono" spellcheck="false" placeholder="disabled" :disabled="busy" />
      </template>
      <label v-else :for="`edit-answer-${caseId}`">参考答案</label>
      <textarea v-if="kind === 'json'" :id="`edit-answer-${caseId}`" v-model="answer" rows="5" class="mono" spellcheck="false" :disabled="busy" />
      <input v-else-if="kind !== 'probe'" :id="`edit-answer-${caseId}`" v-model="answer" :inputmode="kind === 'number' ? 'decimal' : 'text'" :disabled="busy" />
      <p class="field-hint">{{ hint }}</p>
      <details v-if="info.edited" class="nested-details"><summary>原题</summary><pre>标题：{{ info.original_title }}</pre><pre>{{ info.original_prompt }}</pre><pre>{{ kind === 'probe' ? '检测参数' : '参考答案' }}：{{ show(info.original_expected) }}</pre></details>
    </form>
    <div v-if="error" class="alert error" role="alert">
      <span>{{ error }}</span><button v-if="!info && !loading" type="button" class="text-button push-right" @click="load()">重新读取</button>
    </div>
    <template #footer>
      <button v-if="info?.edited" type="button" class="button push-left" :disabled="busy" @click="reset"><RotateCcw :size="15" />恢复原题</button>
      <button type="button" class="button" :disabled="busy" @click="emit('close')">取消</button>
      <button type="button" class="button primary" :disabled="busy || loading || !info" @click="save"><LoaderCircle v-if="busy" :size="15" class="spin" /><Save v-else :size="15" />保存</button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.case-editor textarea { resize: vertical; font-size: calc(13px * var(--font-scale, 1)); line-height: 1.6; }
.case-editor .micro-tag { margin-left: 6px; }
.prompt-count { float: right; font-variant-numeric: tabular-nums; }
.case-editor .nested-details pre { white-space: pre-wrap; overflow-wrap: anywhere; }
.push-left { margin-right: auto; }
</style>

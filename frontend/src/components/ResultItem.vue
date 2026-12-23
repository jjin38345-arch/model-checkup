<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ChevronDown, Clock3, LoaderCircle, Maximize2, PencilLine, Save, Timer, Zap } from 'lucide-vue-next'
import type { TestResult } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, number, resultOutcome, safeArtifactUrl, validScore } from '../utils'
import FingerprintReport from './FingerprintReport.vue'
const props = defineProps<{ result: TestResult; runId: string; moduleName: string }>()
const emit = defineEmits<{ reviewed: [] }>()
const editing = ref(false)
const score = ref<number | ''>('')
const note = ref('')
const error = ref('')
const busy = ref(false)
const artifact = computed(() => safeArtifactUrl(props.result.artifact_url, window.location.origin))
const artifactFailed = ref(false)
const frame = ref<HTMLIFrameElement>()
const frameHeight = ref(480)
let grows = 0
// 预览框默认按 16:10 的比例（360–720px）；只有页面内容确实放不下时才加高，最多 1200px、调整 3 次。
// 用 100vh 撑满窗口的页面不会因此越撑越高。只接受来自本预览框的消息。
function fitFrame() {
  const width = frame.value?.clientWidth ?? 0
  if (width > 0) { frameHeight.value = Math.round(Math.min(Math.max(width * 0.625, 360), 720)); grows = 0 }
}
function onFrameMessage(event: MessageEvent) {
  if (!frame.value || event.source !== frame.value.contentWindow) return
  const data = event.data as { modelcheckupHeight?: unknown; modelcheckupViewport?: unknown } | null
  const height = Number(data?.modelcheckupHeight), viewport = Number(data?.modelcheckupViewport)
  if (!Number.isFinite(height) || height <= 0 || !Number.isFinite(viewport) || height <= viewport + 2 || grows >= 3) return
  grows += 1
  frameHeight.value = Math.min(Math.max(Math.ceil(height) + 4, frameHeight.value), 1200)
}
function fullscreen() { void frame.value?.requestFullscreen?.() }
onMounted(() => window.addEventListener('message', onFrameMessage))
onBeforeUnmount(() => window.removeEventListener('message', onFrameMessage))
const isHtml = computed(() => !!artifact.value && artifact.value.split('?')[0].endsWith('.html'))
const outcome = computed(() => resultOutcome(props.result))
const hasScore = computed(() => !['fingerprint', 'speed'].includes(props.result.module) && validScore(props.result))
const canReview = computed(() => props.result.module === 'svg' && !!props.result.artifact_url && ['passed', 'failed', 'review'].includes(props.result.status))
const canSave = computed(() => typeof score.value === 'number' && Number.isFinite(score.value) && score.value >= 0 && score.value <= 100 && note.value.trim().length > 0)
const json = (value: unknown) => JSON.stringify(value, null, 2)
function edit() { score.value = props.result.score ?? ''; note.value = ''; error.value = ''; editing.value = true }
async function save() {
  if (!canSave.value || busy.value) return
  busy.value = true; error.value = ''
  try { await api.review(props.runId, props.result.id, { score: Number(score.value), note: note.value.trim() }); editing.value = false; emit('reviewed') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <details class="result-item">
    <summary class="result-summary"><span class="result-status-marker" :class="result.status" /><div class="result-title"><strong>{{ result.title }}</strong><span><span class="mono">{{ result.model }}</span><span class="dot-separator">·</span>{{ moduleName }}</span><span class="result-conclusion" :class="outcome.tone">{{ hasScore ? result.reason || outcome.title : outcome.title }}</span></div><span class="badge result-badge" :class="outcome.tone === 'good' ? 'success' : outcome.tone === 'bad' ? 'error' : outcome.tone === 'warning' ? 'review' : 'neutral'">{{ outcome.badge }}</span><span v-if="hasScore" class="result-score">{{ number(result.score, 1) }}<small> / 100</small></span><ChevronDown :size="17" class="disclosure-icon" /></summary>
    <div class="result-content">
      <FingerprintReport v-if="result.module === 'fingerprint'" :result="result" />
      <div v-else class="result-reason"><strong>{{ outcome.title }}</strong><p>{{ outcome.detail }}</p></div>
      <p v-if="result.previous_errors?.length" class="small muted">这是重试后的结果；之前失败 {{ result.previous_errors.length }} 次：{{ result.previous_errors.join('；') }}</p>
      <div v-if="result.last_rescore" class="alert success rescore-note"><strong>已离线重判 · {{ result.last_rescore.scoring_version }}</strong><span>{{ dateTime(result.last_rescore.at) }} · 来源 {{ result.last_rescore.source }}；原结果 {{ result.last_rescore.previous.status }} / {{ result.last_rescore.previous.score ?? '—' }}，回答未改变。</span></div>
      <details v-if="result.rescore_history?.length" class="nested-details"><summary>离线重判审计 <span class="count">{{ result.rescore_history.length }}</span></summary><pre>{{ json(result.rescore_history) }}</pre></details>
      <details v-if="result.case_snapshot" class="nested-details"><summary>本次题面与评分依据</summary><template v-for="(message, i) in result.case_snapshot.messages" :key="i"><pre v-if="typeof message.content === 'string'">{{ message.content }}</pre><template v-else v-for="(part, j) in message.content" :key="j"><pre v-if="part.type === 'text'">{{ part.text }}</pre><img v-else-if="part.type === 'image_url' && part.image_url?.url.startsWith('data:image/png;base64,')" :src="part.image_url.url" alt="本次测试的原始题图" style="max-width:100%;max-height:480px" /></template></template><p class="small muted">来源 {{ result.case_snapshot.source }} · 题包 {{ result.case_snapshot.pack_version }}</p><pre>评分器：{{ result.case_snapshot.scorer }}\n参考答案：{{ json(result.case_snapshot.expected) }}</pre></details>
      <div class="performance-grid"><div><span><Timer :size="13" />首事件</span><strong>{{ number(result.metrics.first_event_ms) }} <small>ms</small></strong></div><div><span><Zap :size="13" />首文本</span><strong>{{ number(result.metrics.first_text_ms) }} <small>ms</small></strong></div><div><span><Clock3 :size="13" />总耗时</span><strong>{{ number(result.metrics.total_ms) }} <small>ms</small></strong></div><div><span>输入 / 输出 tokens</span><strong>{{ number(result.metrics.input_tokens) }} / {{ number(result.metrics.output_tokens) }}</strong></div><div><span>端到端 token 吞吐</span><strong>{{ number(result.metrics.tokens_per_second, 1) }} <small>tok/s</small></strong></div></div>
      <details class="nested-details"><summary>模型原始回答<span class="small muted">纯文本 · 不执行代码</span></summary><pre v-if="result.answer" class="answer-text">{{ result.answer }}</pre><p v-else class="answer-empty">{{ result.status === 'unsupported' ? '模型不支持此测试，N/A 不参与能力评分。' : result.status === 'error' ? '此次请求未获得有效回答，请查看判定说明与尝试记录。' : result.status === 'cancelled' ? '此项已取消，没有可用回答。' : '暂无回答内容。' }}</p></details>
      <div v-if="artifact && isHtml" class="artifact-preview"><h3>生成结果预览 · 动画</h3>
        <p v-if="result.watermark_code" class="small muted watermark-line">
          校验码 <strong class="mono">{{ result.watermark_code }}</strong> ·
          <span v-if="result.watermark_text_found === true">静态文字中已找到</span>
          <span v-else-if="result.watermark_text_found === false">静态文字中未找到</span>
          <span v-else>未核验静态文字</span>，请在画面右下角核对。
        </p>
        <p class="field-hint">HTML 动画不调用模型裁判，只能人工评审；静态文字检查不等于动态效果评分。</p>
        <iframe ref="frame" :src="artifact" sandbox="allow-scripts" referrerpolicy="no-referrer" loading="lazy" title="模型生成的 HTML 动画" @load="fitFrame" :style="{ width: '100%', height: `${frameHeight}px`, border: '1px solid var(--border)', borderRadius: '8px', background: '#fff', resize: 'vertical', display: 'block' }" /><p class="small muted">在隔离沙箱中播放：不能联网、读不到本工作台的数据。默认按 16:10 显示，内容放不下时自动加高，也可拖动右下角调整。<button class="text-button" type="button" @click="fullscreen"><Maximize2 :size="13" />全屏</button> · <a :href="artifact" target="_blank" rel="noopener noreferrer">新窗口打开</a></p></div><div v-else-if="artifact && !artifactFailed" class="artifact-preview"><h3>生成结果预览</h3><img :src="artifact" alt="模型生成的 SVG 结果，仅作为图像预览" loading="lazy" @error="artifactFailed = true" /><p class="small muted">通过图像标签显示，不执行 SVG 脚本或回答内容。</p></div><p v-else-if="result.artifact_url" class="small muted">预览不可用或地址未通过同源安全检查；可在导出的记录中查看原始信息。</p>
      <details v-if="result.fingerprint != null" class="nested-details"><summary>指纹原始数据<span class="small muted">高级 · 非真伪概率</span></summary><p class="small muted">只描述与库内数据的相似程度。覆盖不足或未知模型不应强行判断。</p><pre>{{ json(result.fingerprint) }}</pre></details>
      <details v-if="result.judge != null" class="nested-details"><summary>裁判意见<span class="small muted">辅助评审，不替代人工</span></summary><pre>{{ json(result.judge) }}</pre></details>
      <details v-if="result.attempts?.length" class="nested-details"><summary>请求尝试记录 <span class="count">{{ result.attempts.length }}</span></summary><pre>{{ json(result.attempts) }}</pre></details>
      <details v-if="result.reviews?.length" class="nested-details"><summary>人工评审记录 <span class="count">{{ result.reviews.length }}</span></summary><pre>{{ json(result.reviews) }}</pre></details>
      <div v-if="canReview" class="review-section"><div class="review-heading"><div><strong>人工评审</strong><p class="small muted">结合题目与回答评分，记录判断依据。请求错误与 N/A 不应被当作答错。</p></div><button v-if="!editing" class="button small-button" @click="edit"><PencilLine :size="14" />{{ result.reviews?.length ? '编辑评分' : '人工评分' }}</button></div><form v-if="editing" class="review-form" @submit.prevent="save"><div><label :for="`score-${result.id}`">分数（0–100）</label><input :id="`score-${result.id}`" v-model.number="score" type="number" min="0" max="100" step="0.1" required :disabled="busy" /></div><div class="review-note"><label :for="`note-${result.id}`">评审依据</label><textarea :id="`note-${result.id}`" v-model="note" rows="2" maxlength="2000" placeholder="说明正确之处、遗漏或错误…" required :disabled="busy" /></div><div v-if="error" class="alert error" role="alert">{{ error }}</div><div class="button-row review-actions"><button type="button" class="button small-button" :disabled="busy" @click="editing = false">取消</button><button type="submit" class="button primary small-button" :disabled="!canSave || busy"><LoaderCircle v-if="busy" class="spin" :size="14" /><Save v-else :size="14" />保存评分</button></div></form></div>
    </div>
  </details>
</template>

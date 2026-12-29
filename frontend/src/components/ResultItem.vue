<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { ChevronDown, Clock3, LoaderCircle, PencilLine, RotateCcw, Save, Timer, Zap } from 'lucide-vue-next'
import type { RunConfig, TestResult } from '../types'
import { api } from '../api'
import { useResultDetail } from '../useRunReport'
import { dateTime, displayStatus, errorMessage, number, outputLimit, resultEffort, resultLabels, resultOutcome, validScore } from '../utils'
import ArtifactPreview from './ArtifactPreview.vue'
import FingerprintReport from './FingerprintReport.vue'

const props = defineProps<{ result: TestResult; runId: string; moduleName: string; config?: RunConfig; live?: boolean }>()
const emit = defineEmits<{ reviewed: []; retest: [result: TestResult] }>()
const { expanded, detail, loadError, retryDetail } = useResultDetail(() => props.runId, () => props.result)
const evidence = ref(new Set<string>())
const status = computed(() => displayStatus(props.result))
const outcome = computed(() => resultOutcome(props.result))
const truncated = computed(() => status.value === 'truncated')
const limit = computed(() => outputLimit(detail.value || props.result, props.config))
const hasScore = computed(() => validScore(props.result))
const canPreview = computed(() => detail.value?.module === 'svg' && !!detail.value.artifact_url
  && ['passed', 'failed', 'review'].includes(status.value))
const editing = ref(false)
const score = ref<number | ''>('')
const note = ref('')
const error = ref('')
const busy = ref(false)
const canSave = computed(() => typeof score.value === 'number' && Number.isFinite(score.value)
  && score.value >= 0 && score.value <= 100 && note.value.trim().length > 0)
const json = (value: unknown) => JSON.stringify(value, null, 2)
const records = computed(() => {
  const row = detail.value
  if (!row) return []
  return [
    { label: '请求尝试记录', value: row.attempts },
    { label: '指纹原始数据', value: row.fingerprint },
    { label: '裁判意见（仅供参考）', value: row.case_id === 'svg.pelican' ? null : row.judge },
    { label: '人工评审记录', value: row.reviews },
    { label: '离线重判审计', value: row.rescore_history },
  ].filter(item => Array.isArray(item.value) ? item.value.length : item.value != null)
})

function toggle(event: Event) { expanded.value = (event.currentTarget as HTMLDetailsElement).open }
function showEvidence(key: string, event: Event) {
  if ((event.currentTarget as HTMLDetailsElement).open) evidence.value.add(key)
  else evidence.value.delete(key)
}

watch(detail, () => evidence.value.clear())
function edit() {
  score.value = detail.value?.score ?? ''
  note.value = error.value = ''
  editing.value = true
}
let disposed = false
onBeforeUnmount(() => { disposed = true })
async function save() {
  if (props.live || !canPreview.value || !canSave.value || busy.value) return
  busy.value = true
  error.value = ''
  try {
    await api.review(props.runId, props.result.id, { score: Number(score.value), note: note.value.trim() })
    if (disposed) return
    editing.value = false
    emit('reviewed')
  } catch (e) { if (!disposed) error.value = errorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <details :id="`result-${result.id}`" class="result-item" @toggle.self="toggle">
    <summary class="result-summary">
      <span class="result-status-marker" :class="status" />
      <span class="result-title">
        <strong>{{ result.title || result.case_id }}</strong>
        <span><span class="mono">{{ result.model }}</span> · {{ moduleName }}<template v-if="(config?.repeats ?? 1) > 1 || (result.repeat ?? 1) > 1"> · 第 {{ result.repeat ?? 1 }} 次</template></span>
        <span class="result-conclusion" :class="outcome.tone">{{ hasScore && status !== 'review' ? result.reason || outcome.title : outcome.title }}</span>
      </span>
      <span class="badge result-badge" :class="outcome.tone === 'good' ? 'success' : outcome.tone === 'bad' ? 'error' : outcome.tone === 'warning' ? 'review' : 'neutral'">{{ outcome.badge }}</span>
      <span v-if="hasScore" class="result-score">{{ number(result.score, 1) }}<small> / 100</small></span>
      <ChevronDown :size="17" class="disclosure-icon" />
    </summary>
    <div v-if="expanded" class="result-content">
      <div v-if="truncated" class="alert warning limit-warning">
        <strong>{{ outcome.title }}</strong>
        <span>{{ outcome.detail }}</span>
        <span v-if="result.module === 'svg'">没有可预览的完整作品，无法离线补回。提高上限可能增加费用，也不保证一定完成。</span>
        <button v-if="!live" class="button primary" @click="emit('retest', result)"><RotateCcw :size="15" />调整预算，只重测这题</button>
      </div>
      <div v-if="loadError" role="alert" class="alert error">{{ loadError }}<button class="text-button" @click="retryDetail">重试读取</button></div>
      <div v-else-if="!detail" role="status" class="inline-icon muted"><LoaderCircle class="spin" :size="17" />读取本题详情…</div>
      <template v-else>
        <FingerprintReport v-if="detail.module === 'fingerprint'" :result="detail" />
        <div v-else-if="!truncated" class="result-reason"><strong>{{ resultOutcome(detail).title }}</strong><p>{{ resultOutcome(detail).detail }}</p></div>
        <p v-else class="small muted">原记录：{{ detail.reason }}</p>
        <p class="small muted">推理档位 · {{ resultEffort(detail, config?.reasoning_effort) }}<template v-if="detail.protocol"> · 协议 {{ detail.protocol }}</template><template v-if="detail.scoring_version"> · {{ detail.scoring_version }}</template></p>
        <p v-if="detail.previous_errors?.length" class="alert warning">此前请求失败 {{ detail.previous_errors.length }} 次：{{ detail.previous_errors.join('；') }}</p>
        <p v-if="detail.last_rescore" class="alert success">已离线重判 · {{ detail.last_rescore.scoring_version }} · {{ dateTime(detail.last_rescore.at) }}，来源 {{ detail.last_rescore.source }}；原结果 {{ resultLabels[detail.last_rescore.previous.status] }} / {{ detail.last_rescore.previous.score ?? '—' }}，回答未改变。</p>
        <ArtifactPreview v-if="canPreview" :run-id="runId" :result="detail" />
        <p v-else-if="!truncated && detail.module === 'svg'" class="small muted">没有保存可预览的完整作品。可查看原始回答与判定依据。</p>
        <dl class="evidence-strip">
          <div><dt>请求输出上限</dt><dd>{{ limit == null ? '未记录' : `${number(limit)} tokens` }}</dd></div>
          <div><dt>上游输入 / 输出 tokens</dt><dd>{{ number(detail.metrics.input_tokens) }} / {{ number(detail.metrics.output_tokens) }}</dd></div>
          <div><dt>推理 tokens</dt><dd>{{ detail.metrics.reasoning_tokens == null ? '未报告' : number(detail.metrics.reasoning_tokens) }}</dd></div>
          <div><dt>终止原因</dt><dd>{{ [detail.finish_reason, detail.finish_detail].filter(Boolean).join(' · ') || '未记录' }}</dd></div>
        </dl>
        <p v-if="truncated" class="small muted">用量以上游报告为准，未报告推理用量时，不能依据空正文或首文本时间推断其占比。</p>
        <div class="performance-grid">
          <div><span><Timer :size="13" />首事件</span><strong>{{ number(detail.metrics.first_event_ms) }} <small>ms</small></strong></div>
          <div><span><Zap :size="13" />首文本</span><strong>{{ number(detail.metrics.first_text_ms) }} <small>ms</small></strong></div>
          <div><span><Clock3 :size="13" />总耗时</span><strong>{{ number(detail.metrics.total_ms) }} <small>ms</small></strong></div>
          <div><span>端到端吞吐</span><strong>{{ number(detail.metrics.tokens_per_second, 1) }} <small>tok/s</small></strong></div>
        </div>
        <details class="nested-details" @toggle.self="showEvidence('answer', $event)">
          <summary>模型原始回答<span class="small muted">纯文本 · 不执行代码</span></summary>
          <template v-if="evidence.has('answer')">
            <pre v-if="detail.answer" class="answer-text">{{ detail.answer }}</pre>
            <p v-else class="answer-empty">{{ truncated ? '没有保存回答正文，不能据此推断推理用量。' : status === 'unsupported' ? '不支持此测试，N/A 不参与评分。' : '未记录回答正文，请核对判定说明及尝试记录。' }}</p>
          </template>
        </details>
        <details v-if="detail.case_snapshot" class="nested-details" @toggle.self="showEvidence('case', $event)">
          <summary>本次题面与评分依据</summary>
          <template v-if="evidence.has('case')">
            <template v-for="(message, i) in detail.case_snapshot.messages" :key="i">
              <pre v-if="typeof message.content === 'string'">{{ message.content }}</pre>
              <template v-else><template v-for="(part, j) in message.content" :key="j">
                <pre v-if="part.type === 'text'">{{ part.text }}</pre>
                <img v-else-if="part.type === 'image_url' && part.image_url?.url.startsWith('data:image/png;base64,')" :src="part.image_url.url" alt="本次测试的原始题图" />
              </template></template>
            </template>
            <p class="small muted">来源 {{ detail.case_snapshot.source }} · 题包 {{ detail.case_snapshot.pack_version }} · 评分器 {{ detail.case_snapshot.scorer }}</p>
            <pre>参考答案：{{ json(detail.case_snapshot.expected) }}</pre>
          </template>
        </details>
        <details v-for="item in records" :key="item.label" class="nested-details" @toggle.self="showEvidence(item.label, $event)">
          <summary>{{ item.label }}<span v-if="Array.isArray(item.value)" class="count">{{ item.value.length }}</span></summary>
          <pre v-if="evidence.has(item.label)">{{ json(item.value) }}</pre>
        </details>
        <div v-if="canPreview && !live" class="review-section">
          <div class="review-heading">
            <div><strong>人工评审</strong><p class="small muted">对照题面检查画面，记录评分依据。保存后会更新本报告。</p></div>
            <button v-if="!editing" class="button small-button" @click="edit"><PencilLine :size="14" />{{ detail.reviews?.length ? '编辑评分' : '人工评分' }}</button>
          </div>
          <form v-if="editing" class="review-form" @submit.prevent="save">
            <div><label :for="`score-${detail.id}`">分数（0–100）</label><input :id="`score-${detail.id}`" v-model.number="score" type="number" min="0" max="100" step="0.1" required :disabled="busy" /></div>
            <div><label :for="`note-${detail.id}`">评审依据</label><textarea :id="`note-${detail.id}`" v-model="note" rows="2" maxlength="2000" placeholder="说明正确之处、遗漏或错误…" required :disabled="busy" /></div>
            <div v-if="error" class="alert error" role="alert">{{ error }}</div>
            <div class="button-row review-actions"><button type="button" class="button small-button" :disabled="busy" @click="editing = false">取消</button><button type="submit" class="button primary small-button" :disabled="!canSave || busy"><LoaderCircle v-if="busy" class="spin" :size="14" /><Save v-else :size="14" />保存评分</button></div>
          </form>
        </div>
      </template>
      <div v-if="!truncated && !live" class="single-retest">
        <span class="small muted">复制本题到新测试，需确认费用，不会覆盖当前结果。</span>
        <button class="text-button" @click="emit('retest', result)"><RotateCcw :size="14" />只重测这题</button>
      </div>
    </div>
  </details>
</template>

<style scoped>
.result-item { scroll-margin-top: 86px; overflow-wrap: anywhere; }
.result-title strong, .result-reason strong { font-size: calc(14px * var(--font-scale)); }
.result-title > span, .performance-grid > div > span { font-size: calc(12px * var(--font-scale)); }
.result-title > .result-conclusion { font-size: calc(13px * var(--font-scale)); }
.result-item:not([open]) .result-conclusion { display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; }
.result-title > .warning { color: var(--warning); }
.result-content { min-width: 0; }
.limit-warning { display: grid; justify-items: start; margin-top: 0; }
.limit-warning .button { margin-top: 4px; white-space: normal; }
.evidence-strip, .performance-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(145px, 100%), 1fr)); gap: 12px; margin: 16px 0; padding: 13px 15px; }
.evidence-strip { border-inline-start: 2px solid var(--border-strong); padding-block: 4px; }
.evidence-strip dt { color: var(--muted); font-size: calc(12px * var(--font-scale)); }
.evidence-strip dd, .performance-grid strong { margin: 4px 0 0; font-size: calc(13px * var(--font-scale)); font-weight: 600; font-variant-numeric: tabular-nums; }
.nested-details img { max-width: 100%; max-height: 480px; }
.nested-details summary { flex-wrap: wrap; }
.single-retest { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; padding-top: 14px; margin-top: 14px; border-top: 1px solid var(--border); }
@media (max-width: 620px) {
  .evidence-strip, .performance-grid { grid-template-columns: repeat(2, minmax(0, 1fr)); padding: 12px; }
  .result-content .alert { flex-wrap: wrap; }
}
</style>

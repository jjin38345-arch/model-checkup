<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import type { RunDetail } from '../types'
import { modelOverview, number, resultOutcome, validRatio } from '../utils'
import FingerprintReport from './FingerprintReport.vue'
import FingerprintRounds from './FingerprintRounds.vue'

const props = defineProps<{ run: RunDetail }>()
const selectedModel = ref('')
const models = computed(() => Array.from(new Set([
  ...props.run.models,
  ...props.run.config.models,
  ...props.run.results.map(result => result.model),
])))

// A refreshed run object must not undo the user's model selection.
watch(models, available => {
  if (!available.includes(selectedModel.value)) selectedModel.value = available[0] ?? ''
}, { immediate: true })

const results = computed(() => props.run.results.filter(result => result.model === selectedModel.value))
const overview = computed(() => modelOverview(results.value))
const roundSummary = computed(() => (props.run.fingerprint_summary ?? []).filter(item => item.model === selectedModel.value))
const fingerprintIds = computed(() => new Set(overview.value.fingerprints.map(result => result.id)))
const rows = computed(() => {
  const totals = new Map<string, number>()
  const seen = new Map<string, number>()
  for (const result of results.value) totals.set(result.case_id, (totals.get(result.case_id) ?? 0) + 1)
  return results.value.map(result => {
    const occurrence = (seen.get(result.case_id) ?? 0) + 1
    seen.set(result.case_id, occurrence)
    const recordedRepeat = typeof result.repeat === 'number' && Number.isInteger(result.repeat) && result.repeat >= 1
      ? result.repeat
      : null
    const repeated = (totals.get(result.case_id) ?? 0) > 1 || props.run.config.repeats > 1 || (recordedRepeat ?? 0) > 1
    return {
      result,
      outcome: resultOutcome(result),
      isFingerprint: fingerprintIds.value.has(result.id),
      repeat: repeated ? recordedRepeat ?? occurrence : null,
    }
  })
})

const objectiveRate = computed(() => {
  const rate = overview.value.objectiveRate
  return rate !== null && validRatio(rate / 100) ? rate : null
})
const rateLabel = computed(() => objectiveRate.value === null ? '未记录' : `${number(objectiveRate.value, 1)}%`)
const ringBackground = computed(() => objectiveRate.value === null
  ? 'var(--border)'
  : `conic-gradient(var(--primary) ${objectiveRate.value}%, var(--border) 0)`)

function metric(value: number | null | undefined, unit: string, digits = 0, divisor = 1): string {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? `${number(value / divisor, digits)} ${unit}`
    : '未记录'
}
</script>

<template>
  <section class="report-summary" aria-label="模型检测总览">
    <header class="summary-header">
      <div class="summary-heading">
        <h2>结果概览</h2>
      </div>
      <label v-if="models.length > 1" class="model-selector">
        <span>选择总览模型</span>
        <select v-model="selectedModel" aria-label="选择总览模型">
          <option v-for="model in models" :key="model" :value="model">{{ model }}</option>
        </select>
      </label>
    </header>

    <div class="summary-columns">
      <div class="conclusion-column">
        <div class="selected-model">
          <span>检测模型</span>
          <strong>{{ selectedModel || '尚无模型' }}</strong>
        </div>

        <div v-if="overview.objectiveTotal > 0" class="objective-summary">
          <div
            class="objective-ring"
            :style="{ background: ringBackground }"
            role="img"
            :aria-label="`客观题通过率 ${rateLabel}，通过 ${overview.objectivePassed} / ${overview.objectiveTotal} 项`"
          >
            <div class="ring-content" aria-hidden="true">
              <strong :class="{ 'rate-missing': objectiveRate === null }">{{ rateLabel }}</strong>
              <span>客观题通过率</span>
            </div>
          </div>
          <p class="objective-count">通过 <strong>{{ overview.objectivePassed }}</strong> / {{ overview.objectiveTotal }} 项</p>
        </div>

        <div class="conclusion-copy" :class="{ 'text-conclusion': overview.objectiveTotal === 0 }">
          <h3>{{ results.length ? overview.headline : '等待结果返回' }}</h3>
          <p>{{ results.length ? overview.detail : '当前模型尚未返回结果，结论将在结果到达后更新。' }}</p>
        </div>
  

        <dl class="result-counts">
          <div>
            <dt>已返回结果</dt>
            <dd>{{ results.length }} <small>项</small></dd>
          </div>
          <div>
            <dt>请求错误</dt>
            <dd :class="{ 'count-bad': overview.errorCount > 0 }">{{ overview.errorCount }} <small>项</small></dd>
          </div>
          <div>
            <dt>不支持</dt>
            <dd>{{ overview.unsupportedCount }} <small>项</small></dd>
          </div>
          <div>
            <dt>待评审</dt>
            <dd :class="{ 'count-warning': overview.reviewCount > 0 }">{{ overview.reviewCount }} <small>项</small></dd>
          </div>
        </dl>
      </div>

      <div class="result-column">
        <div class="list-heading">
          <h3>结果清单</h3>
          <span>{{ results.length }} 项已返回</span>
        </div>
        <FingerprintRounds :items="roundSummary" />
        <ol v-if="rows.length" class="outcome-list">
          <li v-for="row in rows" :key="row.result.id" class="outcome-item">
            <div class="item-heading">
              <strong>{{ row.result.title || row.result.case_id }}</strong>
              <span v-if="row.repeat !== null" class="repeat-label">第 {{ row.repeat }} 次</span>
              <span v-if="!row.isFingerprint" class="outcome-badge" :class="`tone-${row.outcome.tone}`">{{ row.outcome.title }}</span>
            </div>
            <FingerprintReport v-if="row.isFingerprint" class="outcome-fingerprint" :result="row.result" compact />
            <p v-else-if="row.result.status !== 'passed' && row.outcome.detail" class="item-detail">{{ row.outcome.detail }}</p>
          </li>
        </ol>
        <div v-else class="waiting-results" role="status">
          <strong>等待逐项结果</strong>
          <p>这里将展示每项测试的结论，无需展开详情。</p>
        </div>
      </div>
    </div>

    <footer class="metrics-footer">
      <div class="metrics-heading">
        <h3>实测指标</h3>
        <span>延迟与吞吐按有效响应取均值；耗时包含已记录的失败尝试，不含裁判调用</span>
      </div>
      <dl class="metrics-strip">
        <div>
          <dt>平均首文本延迟</dt>
          <dd>{{ metric(overview.firstTextMs, 'ms') }}</dd>
        </div>
        <div>
          <dt>平均端到端吞吐</dt>
          <dd>{{ metric(overview.throughput, 'tokens/s', 1) }}</dd>
        </div>
        <div>
          <dt>各项累计耗时</dt>
          <dd>
            {{ metric(overview.totalMs, 's', 1, 1000) }}
            <small>各项耗时相加，非并行墙钟时间</small>
          </dd>
        </div>
      </dl>
    </footer>
  </section>
</template>

<style scoped>
.report-summary {
  min-width: 0;
  margin-bottom: 22px;
  border: 1px solid var(--border);
  border-radius: var(--radius);
  background: var(--surface);
  color: var(--text);
}
.summary-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 16px 24px;
  padding: 18px 22px;
  border-bottom: 1px solid var(--border);
}
.summary-heading { min-width: 0; }
.summary-heading h2 { font-size: calc(15px * var(--font-scale, 1)); }
.summary-heading p { margin-top: 4px; font-size: calc(11px * var(--font-scale, 1)); color: var(--muted); }
.model-selector { width: min(100%, 340px); margin: 0 !important; }
.model-selector > span { display: block; margin-bottom: 5px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.model-selector select { font-size: calc(12px * var(--font-scale, 1)); }
.summary-columns { display: grid; grid-template-columns: minmax(220px, 0.85fr) minmax(0, 2fr); }
.conclusion-column { min-width: 0; padding: 24px; border-right: 1px solid var(--border); }
.selected-model { display: grid; gap: 5px; }
.selected-model > span { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.selected-model > strong { font-size: calc(13px * var(--font-scale, 1)); line-height: 1.7; overflow-wrap: anywhere; }
.objective-summary { display: grid; justify-items: center; gap: 12px; margin: 25px 0 22px; }
.objective-ring { width: 168px; height: 168px; padding: 10px; border-radius: 50%; }
.ring-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 3px;
  width: 100%;
  height: 100%;
  border-radius: 50%;
  background: var(--surface);
}
.ring-content > strong { font-size: calc(31px * var(--font-scale, 1)); font-weight: 650; letter-spacing: -1px; line-height: 1.3; font-variant-numeric: tabular-nums; }
.ring-content > strong.rate-missing { font-size: calc(21px * var(--font-scale, 1)); letter-spacing: 0; }
.ring-content > span, .objective-count { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.objective-count strong { color: var(--text); font-variant-numeric: tabular-nums; }
.conclusion-copy h3 { font-size: calc(15px * var(--font-scale, 1)); line-height: 1.65; overflow-wrap: anywhere; }
.conclusion-copy p { margin-top: 7px; font-size: calc(12px * var(--font-scale, 1)); color: var(--muted); overflow-wrap: anywhere; }
.text-conclusion { margin: 26px 0 22px; }
.text-conclusion h3 { font-size: calc(21px * var(--font-scale, 1)); line-height: 1.5; letter-spacing: -0.35px; }
.scope-note { margin-top: 12px; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.result-counts { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 17px 12px; margin: 23px 0 0; padding-top: 19px; border-top: 1px solid var(--border); }
.result-counts dt { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.result-counts dd { margin: 3px 0 0; font-size: calc(21px * var(--font-scale, 1)); font-weight: 600; font-variant-numeric: tabular-nums; }
.result-counts small { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); font-weight: 400; }
.count-bad { color: var(--danger); }
.count-warning { color: var(--warning); }
.result-column { min-width: 0; padding: 0 24px; }
.list-heading { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 8px; padding: 19px 0 13px; }
.list-heading h3 { font-size: calc(12px * var(--font-scale, 1)); }
.list-heading > span { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.outcome-list { list-style: none; margin: 0; padding: 0; }
.outcome-item { min-width: 0; padding: 12px 0; border-top: 1px solid var(--border); }
.item-heading { display: flex; align-items: baseline; flex-wrap: wrap; gap: 5px 10px; }
.outcome-fingerprint { margin-top: 8px; }
.item-heading > strong { min-width: 0; flex: 1 1 160px; font-size: calc(12px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.repeat-label { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.outcome-badge { display: inline-block; padding: 2px 7px; border-radius: 4px; font-size: calc(10px * var(--font-scale, 1)); line-height: 1.6; overflow-wrap: anywhere; }
.outcome-badge.tone-good { color: var(--primary-text); background: var(--primary-soft); }
.outcome-badge.tone-warning { color: var(--warning); background: var(--warning-soft); }
.outcome-badge.tone-bad { color: var(--danger); background: var(--danger-soft); }
.outcome-badge.tone-neutral { color: var(--muted); background: var(--surface-subtle); }
.item-detail { margin-top: 3px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.waiting-results { display: flex; flex-direction: column; justify-content: center; gap: 5px; min-height: 170px; padding: 24px 0; border-top: 1px solid var(--border); color: var(--muted); }
.waiting-results strong { font-size: calc(13px * var(--font-scale, 1)); color: var(--text); }
.waiting-results p { font-size: calc(12px * var(--font-scale, 1)); }
.metrics-footer { padding: 17px 22px 20px; border-top: 1px solid var(--border); background: var(--surface-subtle); border-radius: 0 0 var(--radius) var(--radius); }
.metrics-heading { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 12px; margin-bottom: 13px; }
.metrics-heading h3 { font-size: calc(12px * var(--font-scale, 1)); }
.metrics-heading > span { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.metrics-strip { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 20px; margin: 0; }
.metrics-strip > div { min-width: 0; }
.metrics-strip > div + div { border-left: 1px solid var(--border); padding-left: 20px; }
.metrics-strip dt { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.metrics-strip dd { margin: 5px 0 0; font-size: calc(18px * var(--font-scale, 1)); line-height: 1.5; font-weight: 600; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.metrics-strip dd > small { display: block; margin-top: 3px; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); font-weight: 400; }
@media (max-width: 900px) {
  .summary-columns { grid-template-columns: 1fr; }
  .conclusion-column { border-right: 0; border-bottom: 1px solid var(--border); }
  .result-counts { grid-template-columns: repeat(4, minmax(0, 1fr)); }
  .objective-summary { margin-top: 20px; }
}
@media (max-width: 560px) {
  .summary-header { padding: 16px; }
  .model-selector { width: 100%; }
  .conclusion-column { padding: 20px 16px; }
  .result-column { padding: 0 16px; }
  .result-counts { grid-template-columns: repeat(2, minmax(0, 1fr)); }
  .metrics-footer { padding: 16px; }
  .metrics-strip { grid-template-columns: 1fr; gap: 12px; }
  .metrics-strip > div + div { border-left: 0; border-top: 1px solid var(--border); padding: 12px 0 0; }
  .metrics-strip dd { font-size: calc(17px * var(--font-scale, 1)); }
}
</style>

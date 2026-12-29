<script setup lang="ts">
import { computed } from 'vue'
import type { TestResult } from '../types'
import { displayStatus, number, percentage, resultOutcome, validRatio } from '../utils'

const props = withDefaults(defineProps<{ result: TestResult; compact?: boolean }>(), { compact: false })
const fingerprint = computed(() => ['error', 'unsupported', 'cancelled', 'truncated'].includes(displayStatus(props.result)) ? null : props.result.fingerprint)
const outcome = computed(() => resultOutcome(props.result))
const tone = computed(() => {
  if (fingerprint.value?.verdict === 'insufficient' || fingerprint.value?.verdict === 'unknown') {
    return outcome.value.tone === 'bad' ? 'bad' : 'warning'
  }
  return outcome.value.tone
})
const similarity = computed(() => {
  const score = fingerprint.value?.score
  return validRatio(score) ? score : null
})
const candidates = computed(() => (fingerprint.value?.candidates ?? []).slice(0, 5).map(candidate => ({
  name: candidate.name,
  id: candidate.id,
  weight: validRatio(candidate.engine_weight) ? candidate.engine_weight : null,
  score: validRatio(candidate.score) ? candidate.score : null,
  matched: fingerprint.value?.verdict === 'matched' && !!fingerprint.value.name && candidate.name === fingerprint.value.name,
})))
const differentReferenceName = computed(() => fingerprint.value?.verdict === 'matched'
  && !!fingerprint.value.name
  && fingerprint.value.name !== props.result.model)
const originalReasons = computed(() => Array.from(new Set([
  fingerprint.value?.reason,
  props.result.reason,
].filter((reason): reason is string => typeof reason === 'string' && reason.trim().length > 0)))
  .filter(reason => reason !== outcome.value.detail))

// Empty sample slots remain explicitly unrecorded; never infer successful samples.
// 旧报告没有逐样本诊断时保留三条未记录占位；新报告按实际尝试次数显示（3–6 条）。
const samples = computed(() => {
  const rows = fingerprint.value?.diagnostics || []
  return (rows.length ? rows : Array.from({ length: 3 }, () => undefined)).map((sample, index) => ({
    name: `样本 ${index + 1}`,
    code: sample?.name,
    accepted: sample?.accepted,
    parsed: sample?.parsed_numbers,
    minimum: sample?.minimum_numbers,
    expected: sample?.expected_count,
    reason: sample?.reason,
  }))
})

function recordedCount(value: number | null | undefined): string {
  return typeof value === 'number' && Number.isFinite(value) && value >= 0
    ? number(value)
    : '未记录'
}
</script>

<template>
  <div class="fingerprint-report" :class="[{ compact }, `fp-tone-${tone}`]" role="group" aria-label="指纹检测报告">
    <div class="fingerprint-conclusion">
      <div class="verdict-heading">
        <strong>{{ outcome.title }}</strong>
        <span class="verdict-badge">{{ outcome.badge }}</span>
      </div>
      <p v-if="outcome.detail && outcome.detail !== outcome.title && (!compact || fingerprint?.verdict !== 'matched')" class="verdict-detail">{{ outcome.detail }}</p>
      <p v-if="fingerprint?.verdict === 'unknown' && outcome.title !== '未匹配到参考型号'" class="explicit-verdict">
        未匹配到参考型号
      </p>
      <p v-if="fingerprint?.verdict === 'insufficient' && !outcome.title.includes('样本不足')" class="explicit-verdict">
        样本不足，无法给出可靠的参考型号归因。
      </p>
      <p v-if="!fingerprint" class="verdict-detail">未记录可用的指纹归因信息，无法确认参考型号。</p>
      <template v-if="!compact"><p v-for="reason in originalReasons" :key="reason" class="source-reason"><span>记录原因：</span>{{ reason }}</p></template>
      <p v-if="differentReferenceName" class="name-notice">
        参考名称与请求名称不同，可能涉及别名或路由，不能单凭此判真伪
      </p>
      <dl v-if="!compact || fingerprint?.verdict === 'matched'" class="fingerprint-facts">
        <div>
          <dt>分布相似度</dt>
          <dd>{{ percentage(similarity) }}</dd>
        </div>
        <div>
          <dt>有效样本</dt>
          <dd>{{ recordedCount(fingerprint?.used_outputs) }}</dd>
        </div>
      </dl>
    </div>

    <section class="candidate-section" aria-label="候选归因权重">
      <div class="section-heading">
        <h4>候选归因权重</h4>
        <span v-if="(fingerprint?.candidates?.length ?? 0) > 5">仅显示前 5 项</span>
      </div>
      <ol v-if="candidates.length" class="candidate-list">
        <li v-for="(candidate, index) in candidates" :key="`${candidate.id ?? candidate.name}-${index}`" class="candidate-row" :class="{ 'candidate-matched': candidate.matched }">
          <span class="candidate-name">{{ candidate.name }}<span v-if="candidate.matched" class="visually-hidden">（匹配参考）</span></span>
          <div class="candidate-track" aria-hidden="true"><span v-if="candidate.weight !== null" :style="{ width: `${candidate.weight * 100}%` }"></span></div>
          <span class="weight-value">{{ percentage(candidate.weight) }}</span>
          <p v-if="!compact" class="candidate-similarity">分布相似度 {{ percentage(candidate.score) }}</p>
        </li>
      </ol>
      <p v-else class="empty-candidates">未提供候选归因数据。</p>
      <p class="interpretation-note"><strong v-if="fingerprint?.verdict === 'unknown'">引擎已拒判，候选仅作诊断。</strong>引擎权重和分布相似度均不是真伪概率，排序沿用原引擎。</p>
    </section>

    <section v-if="!compact" class="diagnostic-section" aria-label="逐样本诊断">
      <div class="section-heading">
        <h4>逐样本诊断</h4>
        <span>缺失信息显示为未记录</span>
      </div>
      <div class="diagnostic-scroll" role="region" aria-label="逐次尝试的有效性与解析数量" tabindex="0">
        <table class="diagnostic-table">
          <thead>
            <tr>
              <th scope="col">样本</th>
              <th scope="col">有效性</th>
              <th scope="col">解析数</th>
              <th scope="col">最低要求</th>
              <th scope="col">目标数</th>
              <th scope="col">原始原因</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(sample, index) in samples" :key="index">
              <th scope="row" :title="sample.code">{{ sample.name }}</th>
              <td>
                <span class="sample-status" :class="{ 'sample-insufficient': sample.accepted === false }">
                  {{ sample.accepted === true ? '有效' : sample.accepted === false ? '未达要求' : '未记录' }}
                </span>
              </td>
              <td>{{ recordedCount(sample.parsed) }}</td>
              <td>{{ recordedCount(sample.minimum) }}</td>
              <td>{{ recordedCount(sample.expected) }}</td>
              <td class="sample-reason">{{ sample.reason || '未记录' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.fingerprint-report {
  --verdict-color: var(--muted);
  --verdict-background: var(--surface-subtle);
  display: grid;
  min-width: 0;
  gap: 18px;
  color: var(--text);
  background: var(--surface);
}
.fp-tone-good { --verdict-color: var(--success); --verdict-background: var(--success-soft); }
.fp-tone-warning { --verdict-color: var(--warning); --verdict-background: var(--warning-soft); }
.fp-tone-bad { --verdict-color: var(--danger); --verdict-background: var(--danger-soft); }
.fingerprint-conclusion { min-width: 0; }
.verdict-heading { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 10px; }
.verdict-heading > strong { min-width: 0; font-size: calc(14px * var(--font-scale, 1)); line-height: 1.6; overflow-wrap: anywhere; }
.verdict-badge { padding: 2px 7px; border-radius: 4px; background: var(--verdict-background); color: var(--verdict-color); font-size: calc(10px * var(--font-scale, 1)); line-height: 1.6; overflow-wrap: anywhere; }
.verdict-detail, .source-reason { margin-top: 6px; color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); overflow-wrap: anywhere; white-space: pre-line; }
.explicit-verdict { margin-top: 6px; color: var(--verdict-color); font-size: calc(12px * var(--font-scale, 1)); font-weight: 550; }
.name-notice { margin-top: 8px; color: var(--warning); font-size: calc(11px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.fingerprint-facts { display: flex; flex-wrap: wrap; gap: 8px 24px; margin: 13px 0 0; }
.fingerprint-facts > div { display: flex; align-items: baseline; gap: 8px; min-width: 0; }
.fingerprint-facts dt { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.fingerprint-facts dd { margin: 0; font-size: calc(12px * var(--font-scale, 1)); font-weight: 600; font-variant-numeric: tabular-nums; }
.candidate-section, .diagnostic-section { min-width: 0; }
.section-heading { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; margin-bottom: 10px; }
.section-heading h4 { margin: 0; font-size: calc(11px * var(--font-scale, 1)); color: var(--muted); font-weight: 500; }
.section-heading > span { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.candidate-list { display: grid; gap: 10px; margin: 0; padding: 0; list-style: none; }
.candidate-row { display: grid; grid-template-columns: minmax(0, 1.3fr) minmax(40px, 1fr) max-content; align-items: center; gap: 3px 12px; min-width: 0; color: var(--muted); }
.candidate-name { min-width: 0; font-size: calc(12px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.weight-value { text-align: right; font-size: calc(12px * var(--font-scale, 1)); font-variant-numeric: tabular-nums; }
.candidate-track { height: 5px; overflow: hidden; border-radius: 4px; background: var(--border); }
.candidate-track > span { display: block; height: 100%; border-radius: inherit; background: var(--muted); opacity: .55; }
.candidate-matched { color: var(--primary-text); font-weight: 600; }
.candidate-matched .candidate-track > span { background: var(--primary); opacity: 1; }
.candidate-similarity { grid-column: 1 / -1; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); font-weight: 400; font-variant-numeric: tabular-nums; }
.empty-candidates { color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); }
.interpretation-note { margin-top: 10px; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.diagnostic-section { padding-top: 17px; border-top: 1px solid var(--border); }
.diagnostic-scroll { max-width: 100%; overflow-x: auto; border: 1px solid var(--border); border-radius: 6px; }
.diagnostic-table { width: 100%; min-width: 570px; border-collapse: collapse; font-size: calc(11px * var(--font-scale, 1)); text-align: left; }
.diagnostic-table th, .diagnostic-table td { padding: 10px 12px; border-bottom: 1px solid var(--border); vertical-align: top; line-height: 1.7; font-variant-numeric: tabular-nums; }
.diagnostic-table thead th { background: var(--surface-subtle); color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); font-weight: 500; white-space: nowrap; }
.diagnostic-table tbody th { max-width: 140px; background: transparent; color: var(--text); font-size: calc(11px * var(--font-scale, 1)); font-weight: 500; white-space: normal; overflow-wrap: anywhere; }
.diagnostic-table tbody tr:last-child > * { border-bottom: 0; }
.sample-status { color: var(--muted); white-space: nowrap; }
.sample-insufficient { color: var(--warning); }
.sample-reason { min-width: 150px; max-width: 330px; color: var(--muted); overflow-wrap: anywhere; white-space: pre-line; }
.compact { gap: 12px; }
.compact .verdict-heading > strong { font-size: calc(12px * var(--font-scale, 1)); font-weight: 550; }
.compact .verdict-detail { font-size: calc(11px * var(--font-scale, 1)); }
.compact .candidate-list { gap: 7px; }
.compact .candidate-name, .compact .weight-value { font-size: calc(11px * var(--font-scale, 1)); }
@media (max-width: 560px) {
  .candidate-row { grid-template-columns: minmax(0, 1.4fr) minmax(32px, .7fr) max-content; gap: 4px 8px; }
  .fingerprint-facts { gap: 7px 18px; }
  .diagnostic-table th, .diagnostic-table td { padding: 9px 10px; }
}
</style>

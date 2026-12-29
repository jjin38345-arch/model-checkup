<script setup lang="ts">
import { computed } from 'vue'
import type { TestResult } from '../types'
import { displayStatus, fingerprintOutcome, number, percentage, validRatio } from '../utils'

const props = withDefaults(defineProps<{ result: TestResult; compact?: boolean }>(), { compact: false })
const fingerprint = computed(() => ['error', 'unsupported', 'cancelled', 'truncated'].includes(displayStatus(props.result)) ? null : props.result.fingerprint)
const outcome = computed(() => fingerprint.value ? fingerprintOutcome(fingerprint.value, props.result.reason) : { title: '未记录指纹结论', detail: props.result.reason || '这条记录没有可用的排名信息。', badge: '无结果', tone: 'bad' as const })
const ranked = computed(() => fingerprint.value?.verdict === 'ranked' || fingerprint.value?.verdict === 'partial')
const candidates = computed(() => (fingerprint.value?.candidates ?? []).slice(0, 5).map((candidate, index) => ({
  key: `${candidate.id ?? candidate.name}-${index}`,
  name: candidate.name,
  family: candidate.family,
  probability: validRatio(candidate.probability) ? candidate.probability : null,
  top: index === 0 && ranked.value,
})))
const hasProbability = computed(() => candidates.value.some(candidate => candidate.probability !== null))
const differentName = computed(() => ranked.value && !!fingerprint.value?.name && fingerprint.value.name !== props.result.model)
// 旧报告没有逐样本诊断时保留三条未记录占位；新报告按实际尝试次数显示（3–6 条）。
const samples = computed(() => {
  const rows = fingerprint.value?.diagnostics || []
  return (rows.length ? rows : Array.from({ length: 3 }, () => undefined)).map((sample, index) => ({
    name: `样本 ${index + 1}`, accepted: sample?.accepted, parsed: sample?.parsed_numbers, minimum: sample?.minimum_numbers, expected: sample?.expected_count, reason: sample?.reason,
  }))
})
const recorded = (value: number | null | undefined) => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? number(value) : '未记录'
</script>

<template>
  <div class="dubias-report" :class="[{ compact }, `tone-${outcome.tone}`]" role="group" aria-label="Dubias 指纹报告">
    <div class="conclusion">
      <div class="heading"><strong>{{ outcome.title }}</strong><span class="badge-tone">{{ outcome.badge }}</span></div>
      <p class="detail">{{ outcome.detail }}</p>
      <p v-if="differentName" class="notice">最像的参考型号与请求的型号不同，可能是别名、路由或换了模型，不能单凭这一项判真伪。</p>
      <dl v-if="!compact && fingerprint" class="facts">
        <div><dt>库内置信度</dt><dd>{{ percentage(fingerprint.probability) }}</dd></div>
        <div><dt>模型家族</dt><dd>{{ fingerprint.family || '未记录' }}</dd></div>
        <div><dt>有效样本</dt><dd>{{ recorded(fingerprint.used_outputs) }} 条<template v-if="fingerprint.diagnostics?.length">（尝试 {{ fingerprint.diagnostics.length }} 条）</template></dd></div>
        <div><dt>参考库</dt><dd>{{ fingerprint.reference_models ?? '—' }} 个模型 · {{ (fingerprint.built_at || '').slice(0, 10) || '日期未记录' }}</dd></div>
      </dl>
    </div>

    <section v-if="ranked && candidates.length" class="candidates" aria-label="库内候选">
      <div class="section-heading"><h4>库内候选{{ hasProbability ? '（置信度）' : '（只排名）' }}</h4><span>前 5 名</span></div>
      <ol class="candidate-list">
        <li v-for="candidate in candidates" :key="candidate.key" class="candidate-row" :class="{ top: candidate.top }">
          <span class="candidate-name">{{ candidate.name }}<small v-if="candidate.family"> · {{ candidate.family }}</small></span>
          <div class="track" aria-hidden="true"><span v-if="candidate.probability !== null" :style="{ width: `${candidate.probability * 100}%` }"></span></div>
          <span class="value">{{ candidate.probability === null ? '—' : percentage(candidate.probability) }}</span>
        </li>
      </ol>
      <p class="note">置信度只在参考库的模型之间分配、合计 100%；库外模型也会得到一个「最像」的候选。</p>
    </section>

    <section v-if="!compact" class="diagnostics" aria-label="逐样本诊断">
      <div class="section-heading"><h4>逐样本诊断</h4><span>每条至少 80 个、且不少于目标数 55% 的有效整数</span></div>
      <div class="table-scroll" role="region" tabindex="0" aria-label="逐次尝试的有效性">
        <table>
          <thead><tr><th scope="col">样本</th><th scope="col">有效性</th><th scope="col">解析数</th><th scope="col">最低要求</th><th scope="col">目标数</th><th scope="col">说明</th></tr></thead>
          <tbody>
            <tr v-for="(sample, index) in samples" :key="index">
              <th scope="row">{{ sample.name }}</th>
              <td :class="{ warn: sample.accepted === false }">{{ sample.accepted === true ? '有效' : sample.accepted === false ? '未达要求' : '未记录' }}</td>
              <td>{{ recorded(sample.parsed) }}</td><td>{{ recorded(sample.minimum) }}</td><td>{{ recorded(sample.expected) }}</td>
              <td class="reason">{{ sample.reason || '未记录' }}</td>
            </tr>
          </tbody>
        </table>
      </div>
    </section>
  </div>
</template>

<style scoped>
.dubias-report { --tone: var(--muted); --tone-bg: var(--surface-subtle); display: grid; gap: 16px; min-width: 0; color: var(--text); }
.tone-good { --tone: var(--success); --tone-bg: var(--success-soft); }
.tone-warning { --tone: var(--warning); --tone-bg: var(--warning-soft); }
.tone-bad { --tone: var(--danger); --tone-bg: var(--danger-soft); }
.heading { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 10px; }
.heading > strong { font-size: calc(14px * var(--font-scale, 1)); line-height: 1.6; overflow-wrap: anywhere; }
.badge-tone { padding: 2px 7px; border-radius: 4px; background: var(--tone-bg); color: var(--tone); font-size: calc(10px * var(--font-scale, 1)); }
.detail { margin-top: 6px; color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); white-space: pre-line; overflow-wrap: anywhere; }
.notice { margin-top: 8px; color: var(--warning); font-size: calc(11px * var(--font-scale, 1)); }
.facts { display: flex; flex-wrap: wrap; gap: 8px 24px; margin: 12px 0 0; }
.facts > div { display: flex; align-items: baseline; flex-wrap: wrap; gap: 4px 8px; min-width: 0; }
.facts dt { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.facts dd { margin: 0; font-size: calc(12px * var(--font-scale, 1)); font-weight: 600; font-variant-numeric: tabular-nums; }
.section-heading { display: flex; align-items: baseline; justify-content: space-between; flex-wrap: wrap; gap: 6px 12px; margin-bottom: 10px; }
.section-heading h4 { margin: 0; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-weight: 500; }
.section-heading > span { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.candidate-list { display: grid; gap: 9px; margin: 0; padding: 0; list-style: none; }
.candidate-row { display: grid; grid-template-columns: minmax(0, 1.4fr) minmax(40px, 1fr) max-content; align-items: center; gap: 12px; color: var(--muted); }
.candidate-name { min-width: 0; font-size: calc(12px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.candidate-name small { font-size: calc(10px * var(--font-scale, 1)); }
.track { height: 5px; overflow: hidden; border-radius: 4px; background: var(--border); }
.track > span { display: block; height: 100%; border-radius: inherit; background: var(--muted); opacity: .55; }
.top { color: var(--primary-text); font-weight: 600; }
.top .track > span { background: var(--primary); opacity: 1; }
.value { text-align: right; font-size: calc(12px * var(--font-scale, 1)); font-variant-numeric: tabular-nums; }
.note { margin-top: 10px; color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.diagnostics { min-width: 0; padding-top: 16px; border-top: 1px solid var(--border); }
.table-scroll { overflow-x: auto; border: 1px solid var(--border); border-radius: 6px; }
table { width: 100%; min-width: 560px; border-collapse: collapse; font-size: calc(11px * var(--font-scale, 1)); text-align: left; }
th, td { padding: 9px 12px; border-bottom: 1px solid var(--border); vertical-align: top; font-variant-numeric: tabular-nums; }
thead th { background: var(--surface-subtle); color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); font-weight: 500; white-space: nowrap; }
tbody th { font-weight: 500; }
tbody tr:last-child > * { border-bottom: 0; }
.warn { color: var(--warning); }
.reason { color: var(--muted); overflow-wrap: anywhere; }
.compact { gap: 10px; }
.compact .heading > strong { font-size: calc(12px * var(--font-scale, 1)); font-weight: 550; }
.compact .detail, .compact .candidate-name, .compact .value { font-size: calc(11px * var(--font-scale, 1)); }
</style>

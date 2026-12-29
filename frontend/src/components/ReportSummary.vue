<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ArrowRight, ChevronRight, CircleAlert, Eye, RotateCcw } from 'lucide-vue-next'
import type { RunDetail, TestResult } from '../types'
import { displayStatus, isLive, modelOverview, number, outputLimit, resultOutcome, validScore } from '../utils'
import FingerprintReport from './FingerprintReport.vue'
import FingerprintRounds from './FingerprintRounds.vue'

const props = defineProps<{ run: RunDetail }>()
const emit = defineEmits<{ locate: [id: string]; retest: [result: TestResult] }>()
const selectedModel = ref('')
const models = computed(() => [...new Set([
  ...props.run.models, ...props.run.config.models, ...props.run.results.map(row => row.model),
])])
watch(models, available => {
  if (available.includes(selectedModel.value)) return
  const urgent = props.run.results.find(row => displayStatus(row) === 'truncated')
    ?? props.run.results.find(row => displayStatus(row) === 'error')
  selectedModel.value = urgent?.model ?? available[0] ?? ''
}, { immediate: true })
const live = computed(() => isLive(props.run.status))
const results = computed(() => props.run.results.filter(row => row.model === selectedModel.value))
const overview = computed(() => modelOverview(results.value))
const roundSummary = computed(() => (props.run.fingerprint_summary ?? []).filter(item => item.model === selectedModel.value))
const fingerprint = computed(() => overview.value.fingerprints.length === 1 ? overview.value.fingerprints[0] : null)
const rows = computed(() => {
  const occurrences = new Map<string, number>()
  return results.value.map(result => {
    const occurrence = (occurrences.get(result.case_id) ?? 0) + 1
    occurrences.set(result.case_id, occurrence)
    const status = displayStatus(result)
    const outcome = resultOutcome(result)
    const priority = status === 'truncated' ? 0 : status === 'error' ? 1 : status === 'failed' ? 2
      : (status === 'review' && !validScore(result)) || outcome.tone === 'warning' ? 3 : 4
    const repeat = (result.repeat ?? 0) > 0 ? result.repeat! : occurrence
    return { result, outcome, priority, repeat }
  }).sort((a, b) => a.priority - b.priority)
})
const primary = computed(() => rows.value[0])
const limit = computed(() => primary.value && outputLimit(primary.value.result, props.run.config))
const evidence = computed(() => {
  const row = primary.value?.result
  if (!row || displayStatus(row) !== 'truncated') return ''
  return [
    row.metrics.output_tokens == null ? '上游输出用量未报告' : `上游报告输出 ${number(row.metrics.output_tokens)} tokens`,
    row.metrics.reasoning_tokens == null ? '推理用量未报告' : `推理 ${number(row.metrics.reasoning_tokens)} tokens`,
    row.finish_reason, row.finish_detail,
  ].filter(Boolean).join(' · ')
})
const title = computed(() => {
  if (!results.value.length) return live.value ? '等待结果返回' : '未收到本模型的结果'
  if (results.value.length === 1 || overview.value.objectiveTotal) return overview.value.headline
  const pending = rows.value.filter(row => row.priority < 4).length
  if (pending) return `${results.value.length} 项已返回，${pending} 项需关注`
  return fingerprint.value ? resultOutcome(fingerprint.value).title : `已返回 ${results.value.length} 项结果`
})
function metric(value: number | null, unit: string, digits = 0, divisor = 1) {
  return value === null ? '未记录' : `${number(value / divisor, digits)} ${unit}`
}
</script>

<template>
  <section class="report-summary panel" aria-label="模型检测总览">
    <div class="summary-grid">
      <div class="conclusion">
        <div class="model-line">
          <h2>{{ live ? '阶段结果' : '结果概览' }}</h2>
          <select v-if="models.length > 1" v-model="selectedModel" aria-label="选择总览模型">
            <option v-for="model in models" :key="model" :value="model">{{ model }}</option>
          </select>
          <span v-else class="mono">{{ selectedModel }}</span>
        </div>
        <h3>{{ title }}</h3>
        <template v-if="overview.objectiveRate !== null">
          <div class="rate">客观题通过率 <strong>{{ number(overview.objectiveRate, 1) }}%</strong></div>
          <div class="rate-bar" aria-hidden="true"><span :style="{ width: `${overview.objectiveRate}%` }" /></div>
          <p class="explanation">{{ overview.detail }}</p>
        </template>
        <p v-else-if="!primary" class="explanation">{{ live ? '已返回的结果会自动出现在这里。' : '可查看运行状态，或选择其他模型。' }}</p>
        <p v-else-if="rows.length === 1 && !overview.truncatedCount" class="explanation">{{ overview.detail }}</p>
        <div v-if="primary && overview.truncatedCount" class="limit-advice">
          <strong v-if="results.length > 1"><CircleAlert :size="15" />{{ overview.truncatedCount }} 项输出截断 · {{ primary.result.title }}</strong>
          <p>本题{{ limit == null ? '达到输出上限' : `输出上限为 ${number(limit)} tokens` }}，没有完整答案，不计分。<template v-if="primary.result.module === 'svg'">未保存完整作品，无法离线补回。</template></p>
          <p class="limit-evidence">{{ evidence }}</p>
          <template v-if="!live">
            <button class="button primary" @click="emit('retest', primary.result)"><RotateCcw :size="16" />调整预算，只重测这题</button>
            <p class="explanation">先核对预算，再确认新测试。提高额度可能增加费用，仍不保证完整生成。</p>
          </template>
        </div>
        <button v-else-if="primary?.result.artifact_url && ['passed', 'failed', 'review'].includes(displayStatus(primary.result))" class="button primary action" @click="emit('locate', primary.result.id)"><Eye :size="16" />{{ live ? '查看作品' : '查看作品与评分' }}</button>
        <button v-else-if="primary" class="text-button action" @click="emit('locate', primary.result.id)">{{ primary.priority < 4 ? '查看首个需关注项' : '查看本题证据' }}<ArrowRight :size="16" /></button>
      </div>
      <div class="quick-list">
        <header><strong>结果索引 · {{ rows.length }} 项</strong><span>优先显示需关注项</span></header>
        <ol v-if="rows.length" :class="{ scrollable: rows.length > 5 }">
          <li v-for="row in rows" :key="row.result.id">
            <button class="jump" @click="emit('locate', row.result.id)">
              <span class="visually-hidden">定位到单题：</span>
              <span>{{ row.result.title || row.result.case_id }}<small v-if="run.config.repeats > 1 || row.repeat > 1"> · 第 {{ row.repeat }} 次</small></span>
              <span :class="`tone-${row.outcome.tone}`">{{ row.outcome.title }}</span>
              <ChevronRight :size="15" />
            </button>
          </li>
        </ol>
        <p v-else class="explanation">{{ live ? '正在等待本模型的首项结果…' : '没有可定位的结果。' }}</p>
        <dl v-if="rows.length" class="metrics">
          <div><dt>平均首文本</dt><dd>{{ metric(overview.firstTextMs, 'ms') }}</dd></div>
          <div><dt>平均吞吐</dt><dd>{{ metric(overview.throughput, 'tok/s', 1) }}</dd></div>
          <div><dt>累计耗时</dt><dd>{{ metric(overview.totalMs, 's', 1, 1000) }}</dd></div>
        </dl>
        <p v-if="rows.length" class="metric-note">延迟与吞吐取有效响应均值，耗时含已记录的失败尝试，与实际等待时间不同。</p>
      </div>
    </div>
    <FingerprintRounds :items="roundSummary" />
    <FingerprintReport v-if="fingerprint && displayStatus(fingerprint) === 'observed'" class="summary-fingerprint" :result="fingerprint" compact />
  </section>
</template>

<style scoped>
.report-summary { overflow-wrap: anywhere; margin-bottom: var(--content-gap, 20px); }
.summary-grid { display: grid; grid-template-columns: minmax(0, .94fr) minmax(0, 1.15fr); }
.summary-grid > div, .summary-fingerprint { min-width: 0; padding: var(--panel-pad, 22px); }
.summary-fingerprint { border-top: 1px solid var(--border); }
.conclusion { background: linear-gradient(130deg, color-mix(in srgb, var(--primary-soft) 70%, transparent), transparent 82%); border-radius: var(--radius) 0 0 var(--radius); }
.model-line, header, .limit-advice strong, .rate { display: flex; align-items: center; flex-wrap: wrap; gap: 8px 14px; }
.model-line h2, header strong { font-size: calc(13px * var(--font-scale)); }
.model-line > span, header span, small, .metric-note, dt { color: var(--muted); font-size: calc(11px * var(--font-scale)); }
.model-line select { flex: 1 1 150px; max-width: 100%; min-width: 0; min-height: 36px; padding-block: 6px; font-size: calc(12px * var(--font-scale)); }
.conclusion h3 { margin: 18px 0 10px; font-size: calc(clamp(19px, 1.9vw, 25px) * var(--font-scale)); line-height: 1.36; letter-spacing: -.02em; }
.rate { justify-content: space-between; color: var(--muted); font-size: calc(12px * var(--font-scale)); }
.rate strong { font-size: calc(17px * var(--font-scale)); color: var(--success); }
.rate-bar { margin: 8px 0 12px; height: 6px; border-radius: 4px; background: var(--border); }
.rate-bar span { display: block; background: var(--success); border-radius: inherit; height: 100%; transition: width .24s var(--ease-out, ease-out); }
.explanation, .limit-advice { font-size: calc(12px * var(--font-scale)); line-height: 1.65; }
.explanation { color: var(--muted); white-space: pre-line; display: -webkit-box; -webkit-line-clamp: 4; -webkit-box-orient: vertical; overflow: hidden; }
.limit-advice { color: var(--warning); margin-top: 12px; }
.limit-advice strong { gap: 5px; margin-bottom: 4px; }
.limit-evidence { margin-top: 6px; color: var(--muted); font-variant-numeric: tabular-nums; }
.limit-advice button, .action { margin: 14px 0 6px; max-width: 100%; white-space: normal; }
.quick-list { border-left: 1px solid var(--border); }
header { justify-content: space-between; margin-bottom: 10px; }
ol { margin: 0; padding: 0; list-style: none; }
.scrollable { max-height: calc(248px * var(--font-scale)); overflow-y: auto; }
li { border-top: 1px solid var(--border); }
.jump { width: 100%; min-height: 45px; display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr) auto; align-items: center; gap: 6px; padding: 10px 4px; border: 0; background: none; text-align: start; color: var(--text); font-size: calc(12px * var(--font-scale)); line-height: 1.5; overflow-wrap: anywhere; transition: background .2s; }
.jump:hover, .jump:focus-visible { background: var(--surface-subtle); }
.jump:focus-visible { outline-offset: -2px; }
.jump > span:last-of-type { text-align: end; font-weight: 550; }
.jump svg { color: var(--muted); }
.tone-good { color: var(--success); } .tone-bad { color: var(--danger); } .tone-warning { color: var(--warning); }
.metrics { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px 14px; margin: 4px 0 8px; padding: 14px 0 0; border-top: 1px solid var(--border); }
dd { font-size: calc(14px * var(--font-scale)); margin: 3px 0 0; font-weight: 600; font-variant-numeric: tabular-nums; }
@media (max-width: 980px) {
  .summary-grid { grid-template-columns: minmax(0, 1fr); }
  .quick-list { border-left: 0; border-top: 1px solid var(--border); }
  .conclusion { border-radius: var(--radius) var(--radius) 0 0; }
}
@media (max-width: 540px) {
  .jump { grid-template-columns: minmax(0, 1fr) auto; gap: 4px; }
  .jump > span:last-of-type { grid-column: 1; text-align: start; }
  .jump svg { grid-area: 1 / 2 / 3 / 3; }
  .metrics { grid-template-columns: 1fr; }
  .metrics div { display: flex; gap: 8px; justify-content: space-between; align-items: baseline; }
  dd { margin: 0; text-align: end; }
}
</style>

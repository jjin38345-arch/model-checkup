<script setup lang="ts">
import { computed } from 'vue'
import type { TokenizerReport } from '../types'
import { percentage } from '../utils'

const props = withDefaults(defineProps<{ report: TokenizerReport; compact?: boolean }>(), { compact: false })
const title = computed(() => {
  const r = props.report
  if (!r.verdict || !r.top) return r.error ? '分词器探测未完成' : '分词器探测没有结论'
  if (r.verdict === 'exact') return `分词器：${r.top.series}（${r.top.lab}）`
  if (r.verdict === 'related') return `库内接近 ${r.top.series}，未精确匹配`
  return '未匹配到库内分词器'
})
const claim = computed(() => {
  const c = props.report.claim
  if (!c) return props.report.verdict ? { text: '所填模型名无法与分词器库对应，不做核对。', tone: 'neutral' } : null
  const expected = c.expected_series?.length ? c.expected_series.join(' / ') : `${c.vendor} 未公开的分词器`
  const text = `所填模型应使用 ${expected}；吻合概率 ${percentage(c.probability)}`
  return c.status === 'consistent' ? { text: `与所填模型一致：${text}`, tone: 'good' }
    : c.status === 'inconsistent' ? { text: `与所填模型不一致：${text}`, tone: 'bad' }
      : { text: `还不能确定：${text}`, tone: 'warning' }
})
</script>

<template>
  <section class="tokenizer-report" :class="{ compact }" aria-label="分词器探测">
    <div class="heading">
      <h4>分词器探测 <small>只作参考</small></h4>
      <span v-if="report.confidence !== null && report.confidence !== undefined" class="confidence">{{ percentage(report.confidence) }}</span>
    </div>
    <strong class="title">{{ title }}</strong>
    <p v-if="claim" class="claim" :class="`tone-${claim.tone}`">{{ claim.text }}</p>
    <p class="note">{{ report.requests }} 次短请求<template v-if="report.answered != null"> · {{ report.answered }} 项有效探测</template><template v-if="report.bank"> · 参考库 {{ report.bank.classes }} 类（{{ report.bank.generated_at.slice(0, 10) }}）</template> · 分词器结果不参与指纹排名</p>
    <p v-if="report.baseline_drift" class="warning">两次对照请求的 token 数不同，可能存在额外开销，结果可能有偏差。</p>
    <p v-if="report.error" class="warning">{{ report.error }}</p>
    <template v-if="!compact">
      <ol v-if="report.classes?.length" class="classes">
        <li v-for="item in report.classes" :key="item.id">
          <span class="series">{{ item.series }}<small> · {{ item.lab }}</small></span>
          <span class="matched">吻合 {{ item.matched }}/{{ item.compared }}</span>
          <span class="value">{{ percentage(item.exact + item.related) }}</span>
        </li>
      </ol>
      <p class="note">只比较接口返回的输入 token 数。多种模型可能共用分词器，中转站也可能自行估算用量，一致不能证明模型身份。</p>
    </template>
  </section>
</template>

<style scoped>
.tokenizer-report { display: grid; gap: 6px; min-width: 0; padding-top: 14px; border-top: 1px solid var(--border); }
.heading { display: flex; align-items: baseline; justify-content: space-between; gap: 10px; }
.heading h4 { margin: 0; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-weight: 500; }
.heading small { font-weight: 400; }
.confidence { font-size: calc(12px * var(--font-scale, 1)); font-weight: 600; font-variant-numeric: tabular-nums; }
.title { font-size: calc(13px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.claim, .warning, .note { font-size: calc(11px * var(--font-scale, 1)); overflow-wrap: anywhere; }
.tone-good { color: var(--success); }
.tone-bad { color: var(--danger); }
.tone-warning, .warning { color: var(--warning); }
.tone-neutral, .note { color: var(--muted); }
.classes { display: grid; gap: 6px; margin: 6px 0 0; padding: 0; list-style: none; }
.classes li { display: grid; grid-template-columns: minmax(0, 1fr) max-content max-content; gap: 12px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-variant-numeric: tabular-nums; }
.series { min-width: 0; overflow-wrap: anywhere; color: var(--text); }
.value { text-align: right; min-width: 48px; }
.compact .title { font-size: calc(12px * var(--font-scale, 1)); }
@media (max-width: 540px) {
  .classes li { grid-template-columns: minmax(0, 1fr) auto; gap: 4px 8px; }
  .series { grid-column: 1 / -1; }
  .heading { flex-wrap: wrap; }
}
</style>

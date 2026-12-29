<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, ChevronDown, Gauge, LoaderCircle, Wallet } from 'lucide-vue-next'
import type { RunConfig, TestCase } from '../types'
import { number } from '../utils'
import { PELICAN } from '../useRunDraft'

const props = defineProps<{
  config: RunConfig
  cases: TestCase[]
  disabledReason: string
  canPreview: boolean
  busy: boolean
  error: string
  needsRefresh?: boolean
}>()
const emit = defineEmits<{ preview: []; refresh: [] }>()
const expanded = ref(false)
const planned = computed(() => props.config.models.length * props.config.case_ids.length * props.config.repeats)
const pelicanLimit = computed(() => props.config.case_output_limits?.[PELICAN])
const categories = computed(() => new Set(props.cases.map(c => c.module)).size)
const generalLimit = computed(() => {
  const cap = props.config.max_output_tokens
  return Number.isInteger(cap) && cap >= 128 && cap <= 8192 ? `${number(cap)} tokens` : '请调整'
})
</script>

<template>
  <aside class="run-summary panel" :class="{ expanded }" aria-label="本次检测预算">
    <header class="panel-heading"><h2><Gauge :size="18" />本次检测</h2><span class="badge neutral">未开始</span></header>
    <div class="budget-body">
      <div class="summary-count"><strong>{{ number(planned) }}</strong><span>项计划测试</span></div>
      <button class="compact-count text-button" type="button" :aria-expanded="expanded" aria-controls="run-budget" @click="expanded = !expanded">
        <span>{{ number(planned) }} 项 · 预算</span><ChevronDown :size="16" />
      </button>
      <section id="run-budget" class="breakdown" aria-label="已选参数">
        <p class="summary-equation">{{ config.models.length }} 个模型 × {{ config.case_ids.length }} 道题 × {{ config.repeats }} 次</p>
        <dl class="summary-list">
          <div v-if="pelicanLimit" class="dedicated"><dt>鹈鹕 / 次</dt><dd>{{ number(pelicanLimit) }} tokens</dd></div>
          <div v-if="!pelicanLimit || config.case_ids.length > 1"><dt>通用上限 / 次</dt><dd>{{ generalLimit }}</dd></div>
          <div><dt>题目分类</dt><dd>{{ categories }} 类</dd></div>
          <div><dt>并发上限</dt><dd>{{ config.concurrency }} 个请求</dd></div>
          <div><dt>模型裁判</dt><dd>{{ config.judge ? '启用 · 额外费用' : '关闭' }}</dd></div>
        </dl>
        <div class="cost-note"><Wallet :size="17" /><p>测试项数不等于请求数。工具、指纹补采和重试等会增加调用，单轮最多 240 次。预览核对上限，实际费用以服务商账单为准。</p></div>
        <p v-if="cases.some(c => c.manual)" class="small muted summary-hint">含人工评审题，可在报告中评分。</p>
        <p v-if="cases.some(c => c.requires_vision)" class="small muted summary-hint">含视觉题，不支持时标记 N/A。</p>
      </section>
      <div v-if="error" class="alert error" role="alert">
        <span>{{ error }}</span>
        <button v-if="needsRefresh" type="button" class="text-button" @click="emit('refresh')">刷新连接</button>
      </div>
      <button class="button primary full-width" :disabled="!canPreview" aria-describedby="preview-hint" @click="emit('preview')">
        <template v-if="busy"><LoaderCircle :size="17" class="spin" />正在预览…</template>
        <template v-else>预览并确认<ArrowRight :size="16" /></template>
      </button>
      <p id="preview-hint" class="summary-bottom" aria-live="polite">{{ disabledReason || '预览不调用模型，确认后才可能计费' }}</p>
    </div>
  </aside>
</template>

<style scoped>
.run-summary { top: 84px; max-height: calc(100dvh - 100px); overflow: auto; background: radial-gradient(ellipse at 100% 0%, var(--primary-soft), transparent 57%), var(--surface); }
.budget-body { padding: var(--panel-pad, 18px); min-width: 0; overflow-wrap: anywhere; }
.summary-count { flex-wrap: wrap; }
.summary-count strong, .summary-list .dedicated { color: var(--primary-text); font-variant-numeric: tabular-nums; }
.summary-list .dedicated dt { color: inherit; }
.summary-list > div { gap: 6px; flex-wrap: wrap; font-size: calc(12px * var(--font-scale, 1)); }
.summary-list dd { margin-left: auto; }
.summary-equation, .summary-bottom { font-size: calc(11px * var(--font-scale, 1)); }
.compact-count { display: none; }
.budget-body .alert { white-space: pre-wrap; max-height: 11em; overflow: auto; flex-wrap: wrap; }
.budget-body .button { white-space: normal; margin-top: 14px; }
@media (min-width: 1051px) and (min-height: 600px) {
  .run-summary { display: grid; grid-template-rows: auto minmax(0, 1fr); }
  .budget-body { display: flex; flex-direction: column; min-height: 0; }
  .breakdown { min-height: 0; overflow: auto; padding-right: 4px; }
  .budget-body .button, .budget-body .summary-bottom { flex-shrink: 0; }
}
@media (max-width: 1050px) {
  .run-summary { position: sticky; z-index: 5; top: auto; bottom: max(8px, env(safe-area-inset-bottom)); margin-top: 18px; max-height: 62dvh; background: var(--surface); box-shadow: var(--shadow-lift, 0 4px 26px color-mix(in srgb, var(--text) 13%, transparent)); }
  .run-summary:hover { transform: none; }
  .run-summary .panel-heading, .summary-count, .run-summary:not(.expanded) .breakdown { display: none; }
  .budget-body { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1.4fr); gap: 6px 10px; padding: 10px 14px; align-items: center; }
  .budget-body .button { margin: 0; grid-column: 2; grid-row: 1; min-width: 0; padding-inline: 5px; }
  .compact-count { display: flex; grid-column: 1; grid-row: 1; justify-content: center; min-height: 40px; white-space: nowrap; }
  .compact-count svg { transition: transform .2s; }
  .expanded .compact-count svg { transform: rotate(180deg); }
  .budget-body .breakdown, .budget-body .alert, .budget-body .summary-bottom { grid-column: 1 / -1; margin: 0; }
  .breakdown .summary-list { margin: 10px 0; }
  .breakdown .summary-list > div { margin-bottom: 4px; }
  .breakdown .summary-equation { padding: 8px 0; }
  .budget-body .alert { max-height: 7em; }
}
@media (max-width: 400px) {
  .budget-body { grid-template-columns: max-content minmax(0, 1fr); gap: 4px; padding: 8px; }
  .compact-count { gap: 3px; }
  .budget-body .button > svg { display: none; }
}
@media (max-height: 480px) { .run-summary { position: static; max-height: none; } }
</style>

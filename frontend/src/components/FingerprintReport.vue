<script setup lang="ts">
import { computed } from 'vue'
import type { TestResult } from '../types'
import DubiasReport from './DubiasReport.vue'
import ModelTraceReport from './ModelTraceReport.vue'
import TokenizerReport from './TokenizerReport.vue'

// 按记录里的引擎分发：旧记录没有 engine 字段，一律按 ModelTrace 显示。
const props = withDefaults(defineProps<{ result: TestResult; compact?: boolean }>(), { compact: false })
const fingerprint = computed(() => props.result.fingerprint)
const engine = computed(() => fingerprint.value?.engine ?? 'modeltrace')
const part = (key: 'dubias' | 'modeltrace'): TestResult => ({ ...props.result, fingerprint: fingerprint.value?.[key] ?? null })
</script>

<template>
  <div class="fingerprint-stack">
    <template v-if="engine === 'both'">
      <section class="engine-block" aria-label="Dubias 结果"><h4 class="engine-title">Dubias</h4><DubiasReport :result="part('dubias')" :compact="compact" /></section>
      <section class="engine-block" aria-label="ModelTrace 结果"><h4 class="engine-title">ModelTrace</h4><ModelTraceReport :result="part('modeltrace')" :compact="compact" /></section>
    </template>
    <DubiasReport v-else-if="engine === 'dubias'" :result="result" :compact="compact" />
    <ModelTraceReport v-else :result="result" :compact="compact" />
    <TokenizerReport v-if="fingerprint?.tokenizer" :report="fingerprint.tokenizer" :compact="compact" />
  </div>
</template>

<style scoped>
.fingerprint-stack { display: grid; gap: 16px; min-width: 0; }
.engine-block { display: grid; gap: 8px; min-width: 0; }
.engine-block + .engine-block { padding-top: 14px; border-top: 1px dashed var(--border); }
.engine-title { margin: 0; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-weight: 600; letter-spacing: .02em; }
</style>

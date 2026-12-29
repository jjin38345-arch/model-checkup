<script setup lang="ts">
import { computed } from 'vue'
import type { FingerprintResult, TestResult } from '../types'
import { displayStatus, resultOutcome } from '../utils'
import DubiasReport from './DubiasReport.vue'
import ModelTraceReport from './ModelTraceReport.vue'
import TokenizerReport from './TokenizerReport.vue'

const props = withDefaults(defineProps<{ result: TestResult; compact?: boolean }>(), { compact: false })
const available = computed(() => !['error', 'unsupported', 'cancelled', 'truncated'].includes(displayStatus(props.result)))
const fingerprint = computed(() => available.value ? props.result.fingerprint : null)
function describe(engine: 'dubias' | 'modeltrace', data?: FingerprintResult | null) {
  const attempts = data?.diagnostics?.length
  return {
    name: engine === 'dubias' ? 'Dubias' : 'ModelTrace',
    component: engine === 'dubias' ? DubiasReport : ModelTraceReport,
    result: { ...props.result, fingerprint: data ?? null, reason: data?.reason || (fingerprint.value?.engine === 'both' ? '' : props.result.reason) },
    version: typeof data?.version === 'string' ? data.version : '未记录',
    models: typeof data?.reference_models === 'number' ? `${data.reference_models} 个模型` : '规模未记录',
    extra: attempts ? Math.max(0, attempts - 3) : null,
  }
}
const engines = computed(() => {
  const fp = fingerprint.value
  if (fp?.engine === 'both') return [describe('dubias', fp.dubias), describe('modeltrace', fp.modeltrace)]
  return [describe(fp?.engine ?? 'modeltrace', fp)]
})
</script>

<template>
  <div class="fingerprint-stack">
    <section v-if="!available" class="result-reason"><strong>{{ resultOutcome(result).title }}</strong><p>{{ resultOutcome(result).detail }}</p></section>
    <template v-else>
      <p v-if="engines.length > 1" class="interpretation">双引擎分别对照各自的参考库。候选和数值不能跨库平均，也不能证明模型身份。</p>
      <div class="engines">
        <section v-for="engine in engines" :key="engine.name" class="engine" :aria-label="`${engine.name} 结果`">
          <header>
            <h4>{{ engine.name }}</h4>
            <span>覆盖 · {{ engine.models }}</span>
            <span>补采 · {{ engine.extra === null ? '未记录' : `${engine.extra} 次` }}</span>
            <span class="version mono">版本 {{ engine.version }}</span>
          </header>
          <component :is="engine.component" :result="engine.result" :compact="compact" />
        </section>
      </div>
      <TokenizerReport v-if="fingerprint?.tokenizer" :report="fingerprint.tokenizer" :compact="compact" />
    </template>
  </div>
</template>

<style scoped>
.fingerprint-stack { display: grid; grid-template-columns: minmax(0, 1fr); gap: 16px; min-width: 0; overflow-wrap: anywhere; }
.engines { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(385px, 100%), 1fr)); gap: 22px; }
.engine { display: grid; grid-template-columns: minmax(0, 1fr); align-content: start; gap: 14px; min-width: 0; }
header { display: flex; flex-wrap: wrap; gap: 4px 14px; align-items: baseline; border-top: 2px solid var(--primary); padding-top: 12px; }
.engine + .engine header { border-color: var(--muted); }
header h4 { font-weight: 650; line-height: 1.4; margin: 0; font-size: calc(15px * var(--font-scale)); }
header span, .interpretation { color: var(--muted); font-size: calc(12px * var(--font-scale)); }
header .version { flex-basis: 100%; font-size: calc(11px * var(--font-scale)); }
</style>

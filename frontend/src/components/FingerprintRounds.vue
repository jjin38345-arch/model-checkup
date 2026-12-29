<script setup lang="ts">
import type { FingerprintRoundSummary } from '../types'
import { percentage } from '../utils'

defineProps<{ items: FingerprintRoundSummary[] }>()
const engineName = (engine: string) => engine === 'dubias' ? 'Dubias' : 'ModelTrace'
</script>

<template>
  <section v-if="items.length" class="fingerprint-rounds" aria-label="指纹多轮汇总">
    <h4>指纹多轮汇总</h4>
    <ul>
      <li v-for="item in items" :key="`${item.case_id}-${item.engine}`">
        <strong>{{ engineName(item.engine) }}</strong>
        <span v-if="item.top">{{ item.rounds }} 轮中 {{ item.agree }} 轮库内最像 {{ item.top }}（一致率 {{ percentage(item.consistency) }}<template v-if="item.mean_probability != null">，该候选平均库内置信度 {{ percentage(item.mean_probability) }}</template>）<template v-if="item.family">；{{ item.family_agree }} 轮最像 {{ item.family }} 家族</template></span>
        <span v-else>{{ item.rounds }} 轮都没有给出{{ item.engine === 'dubias' ? '排名' : '匹配' }}</span>
        <span v-if="item.top && item.rounds > item.decided" class="warning">{{ item.rounds - item.decided }} 轮未得出结论</span>
        <small v-if="item.votes.length > 1">其他：{{ item.votes.slice(1).map(v => `${v.name} ${v.count} 轮`).join('、') }}</small>
      </li>
    </ul>
    <p>多轮结果一致只说明行为稳定，仍不是身份证明。</p>
  </section>
</template>

<style scoped>
.fingerprint-rounds { padding: 16px var(--panel-pad, 20px); border-top: 1px solid var(--border); }
.warning { color: var(--warning); }
h4 { margin: 0 0 8px; color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); font-weight: 500; }
ul { display: grid; gap: 6px; margin: 0; padding: 0; list-style: none; font-size: calc(12px * var(--font-scale, 1)); }
li { display: flex; flex-wrap: wrap; gap: 4px 8px; overflow-wrap: anywhere; }
small, p { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
p { margin-top: 8px; }
</style>

<script setup lang="ts">
import { computed } from 'vue'
import type { EffortLevels, Protocol } from '../types'
import { effortChoices } from '../useRunDraft'

const props = defineProps<{ model: string; protocol: Protocol; levels: EffortLevels | null; modelValue?: string; locked?: boolean }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const selected = computed({
  get: () => props.modelValue ?? '',
  set: (value: string) => emit('update:modelValue', value),
})

const choices = computed(() => effortChoices(props.model, props.protocol, props.levels))
const unavailable = computed(() => !!selected.value && !choices.value.options.includes(selected.value))
</script>

<template>
  <div class="effort-row">
    <code class="mono">{{ model }}</code>
    <select v-model="selected" :disabled="locked" :aria-label="`${model} 的推理档位`">
      <option value="">默认（不指定）</option>
      <option v-if="unavailable" :value="selected" disabled>{{ selected }} · {{ levels ? '需重选' : '保留原档位' }}</option>
      <option v-for="level in choices.options" :key="level" :value="level">
        {{ levels?.labels[level] ? `${levels.labels[level]} · ${level}` : level }}
      </option>
    </select>
    <span v-if="levels && unavailable" class="small invalid-effort">当前协议或型号未列出此档位，{{ locked ? '请转为普通测试后调整' : '请重新选择' }}。</span>
    <span v-else-if="levels && !choices.known" class="small muted">未收录该模型的支持档位，能否生效由上游决定</span>
  </div>
</template>

<style scoped>
.effort-row { display: grid; grid-template-columns: minmax(0, 1fr) minmax(140px, 40%); margin: 0; gap: 5px 12px; }
.effort-row code { max-width: none; font-size: calc(12px * var(--font-scale, 1)); }
.effort-row select { min-width: 0; max-width: none; width: 100%; }
.effort-row .small { grid-column: 1 / -1; font-size: calc(11px * var(--font-scale, 1)); }
.invalid-effort { color: var(--warning); }
@media (max-width: 560px) { .effort-row { grid-template-columns: minmax(0, 1fr); } }
</style>

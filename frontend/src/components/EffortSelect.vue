<script setup lang="ts">
import { computed } from 'vue'
import type { EffortLevels, Protocol } from '../types'

const props = defineProps<{ model: string; protocol: Protocol; levels: EffortLevels | null; modelValue?: string }>()
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()
const selected = computed({
  get: () => props.modelValue ?? '',
  set: (value: string) => emit('update:modelValue', value),
})

// 与后端 levels_for 一致：只归一化查询键，显示和请求仍用原始模型 ID。
const known = computed(() => {
  if (!props.levels) return undefined
  const name = props.model.trim().toLowerCase()
  const base = name.slice(name.lastIndexOf('/') + 1).split(':')[0]
  const table = props.levels.models
  for (const key of [name, base]) {
    if (Object.hasOwn(table, key)) return table[key]
  }
  return undefined
})
const options = computed(() => {
  const levels = props.levels
  if (!levels) return []
  const all = known.value ?? levels.levels
  return props.protocol === 'messages' ? all.filter(level => levels.messages.includes(level)) : all
})
</script>

<template>
  <div class="effort-row">
    <code class="mono">{{ model }}</code>
    <select v-model="selected" :aria-label="`${model} 的推理档位`">
      <option value="">默认（不指定）</option>
      <option v-for="level in options" :key="level" :value="level">
        {{ levels?.labels[level] ? `${levels.labels[level]} · ${level}` : level }}
      </option>
    </select>
    <span v-if="levels && !known" class="small muted">未收录该模型的支持档位，能否生效由上游决定</span>
  </div>
</template>

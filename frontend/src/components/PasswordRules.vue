<script setup lang="ts">
import { computed } from 'vue'
import { Check, Circle } from 'lucide-vue-next'

// 新口令要求：至少 12 位，同时包含字母和数字；加符号或更长更安全。
const props = defineProps<{ value: string }>()
const items = computed(() => [
  { label: '至少 12 位', ok: props.value.length >= 12 },
  { label: '包含字母', ok: /[A-Za-z]/.test(props.value) },
  { label: '包含数字', ok: /[0-9]/.test(props.value) },
])
const strength = computed(() => {
  const v = props.value
  if (!v) return ''
  const kinds = [/[a-z]/, /[A-Z]/, /[0-9]/, /[^A-Za-z0-9]/].filter(re => re.test(v)).length
  if (!items.value.every(item => item.ok)) return '未达要求'
  return v.length >= 16 && kinds >= 3 ? '强' : kinds >= 3 || v.length >= 16 ? '中' : '一般'
})
</script>

<template>
  <div class="password-rules" aria-live="polite">
    <span v-for="item in items" :key="item.label" :class="{ ok: item.ok }"><Check v-if="item.ok" :size="13" /><Circle v-else :size="11" />{{ item.label }}</span>
    <span v-if="strength" class="strength" :class="{ weak: strength === '未达要求' }">强度：{{ strength }}</span>
    <p>可以用字母、数字和符号（如 !@#），也可以是一句好记的长句。口令忘了无法找回，只能重置数据。</p>
  </div>
</template>

<style scoped>
.password-rules { display: flex; flex-wrap: wrap; gap: 6px 14px; margin: 2px 0 6px; color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); }
.password-rules span { display: inline-flex; align-items: center; gap: 4px; }
.password-rules .ok { color: var(--primary-text); }
.strength { margin-left: auto; font-weight: 600; color: var(--primary-text); }
.strength.weak { color: var(--warning); }
.password-rules p { flex-basis: 100%; margin: 0; font-size: calc(11px * var(--font-scale, 1)); }
</style>

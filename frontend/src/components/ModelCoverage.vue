<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { ChevronDown, Database } from 'lucide-vue-next'
import { groupModelCoverage, officialLifecycle, type CoverageTier } from '../modelCoverage'

// 指纹库的覆盖名单展示。只读后端返回的 coverage 原名单，不在前端过滤或重排测试可用模型。
const props = defineProps<{ models: readonly string[]; note?: string }>()
const groups = computed(() => groupModelCoverage(props.models))
const total = computed(() => props.models.length)
const visibleCount = computed(() => groups.value.filter(group => group.expanded).reduce((sum, group) => sum + group.models.length, 0))
// 只记住版本变化过的折叠状态；同一份名单刷新得到新数组引用时不清空用户的展开操作。
const unfolded = ref<Partial<Record<CoverageTier, boolean>>>({})
let previous: { tier: CoverageTier; models: string[] }[] = []
watch(groups, next => {
  if (next.length === previous.length && next.every((group, index) => group.tier === previous[index]!.tier && group.models.length === previous[index]!.models.length && group.models.every((model, i) => model === previous[index]!.models[i]))) return
  previous = next.map(group => ({ tier: group.tier, models: [...group.models] }))
  unfolded.value = {}
}, { immediate: true })
function isOpen(tier: CoverageTier) { return unfolded.value[tier] ?? false }
function onToggle(tier: CoverageTier, event: Event) {
  const open = (event.currentTarget as HTMLDetailsElement).open
  if (unfolded.value[tier] !== open) unfolded.value = { ...unfolded.value, [tier]: open }
}
// 官方依据只对实际在名单里且被核实弃用的型号展示，不在页面上凭空宣传未出现的型号。
const officialNotes = computed(() => props.models.flatMap(model => {
  const entry = officialLifecycle(model)
  return entry && model === entry.id ? [{ id: model, note: entry.note, source: entry.source, verifiedOn: entry.verifiedOn }] : []
}))
</script>

<template>
  <p class="coverage-lead"><Database :size="15" aria-hidden="true" />共 <strong>{{ total }}</strong> 个模型在指纹参考库内，测试可使用完整名单；这里只调整浏览分组。<template v-if="total">默认展开 {{ visibleCount }} 个；其余保留在下方折叠区按需查看。</template></p>
  <div v-if="total" class="coverage-groups">
    <template v-for="group in groups" :key="group.tier">
      <section v-if="group.models.length" class="coverage-group" :data-tier="group.tier" :aria-label="`${group.label}，${group.models.length} 个模型`">
        <details v-if="!group.expanded" class="coverage-more" :open="isOpen(group.tier)" @toggle="onToggle(group.tier, $event)">
          <summary><span class="coverage-summary"><strong class="coverage-label">{{ group.label }}</strong><span class="count">{{ group.models.length }}</span><span class="small muted">{{ group.hint }}</span></span><ChevronDown :size="15" class="coverage-chevron" aria-hidden="true" /></summary>
          <div class="coverage-list coverage-hidden-list"><span v-for="(model, index) in group.models" :key="`${group.tier}-${index}-${model}`" class="badge neutral mono">{{ model }}</span></div>
        </details>
        <div v-else class="coverage-shown">
          <div class="coverage-heading"><strong class="coverage-label">{{ group.label }}</strong><span class="count">{{ group.models.length }}</span><span class="small muted">{{ group.hint }}</span></div>
          <div class="coverage-list"><span v-for="(model, index) in group.models" :key="`${group.tier}-${index}-${model}`" class="badge neutral mono">{{ model }}</span></div>
        </div>
      </section>
    </template>
  </div>
  <p v-else class="small muted">未提供覆盖列表。</p>
  <div v-if="officialNotes.length" class="coverage-evidence"><strong>官方弃用说明（核对日期 {{ officialNotes[0].verifiedOn }}）</strong><ul><li v-for="entry in officialNotes" :key="entry.id"><span class="mono">{{ entry.id }}</span>：{{ entry.note }} <a :href="entry.source" target="_blank" rel="noopener noreferrer">官方弃用文档</a></li></ul></div>
  <p v-if="note" class="field-hint">{{ note }}</p>
</template>

<style scoped>
.coverage-lead { display: flex; align-items: flex-start; gap: 7px; margin: 0; color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); line-height: 1.65; }
.coverage-lead svg { flex-shrink: 0; margin-top: 2px; }
.coverage-lead strong { color: var(--text); }
.coverage-groups { display: grid; gap: 12px; margin-top: 14px; }
.coverage-heading, .coverage-summary { display: flex; align-items: baseline; flex-wrap: wrap; gap: 6px 8px; }
.coverage-heading .coverage-label, .coverage-summary .coverage-label { font-size: calc(13px * var(--font-scale, 1)); color: var(--text); }
.coverage-heading > .small, .coverage-summary > .small { line-height: 1.55; }
.coverage-group .coverage-list { margin-top: 8px; }
.coverage-group .coverage-hidden-list { margin-top: 0; }
.coverage-more { border: 1px solid var(--border); border-radius: 10px; background: var(--surface-subtle); }
.coverage-more > summary { display: flex; align-items: flex-start; justify-content: space-between; gap: 10px; padding: 10px 12px; cursor: pointer; list-style: none; border-radius: 10px; }
.coverage-more > summary::-webkit-details-marker { display: none; }
.coverage-more > summary:hover { background: var(--primary-soft); }
.coverage-more > summary:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
.coverage-chevron { flex-shrink: 0; margin-top: 3px; color: var(--muted); transition: transform .16s ease; }
.coverage-more[open] > summary { border-bottom: 1px solid var(--border); border-radius: 10px 10px 0 0; }
.coverage-more[open] > summary .coverage-chevron { transform: rotate(180deg); }
.coverage-hidden-list { padding: 0 12px 12px; }
.coverage-evidence { margin-top: 12px; padding: 10px 12px; border: 1px solid var(--border); border-radius: 10px; font-size: calc(12px * var(--font-scale, 1)); line-height: 1.65; overflow-wrap: anywhere; }
.coverage-evidence strong { color: var(--text); }
.coverage-evidence ul { margin: 5px 0 0; padding-left: 18px; }
.coverage-evidence a { color: var(--primary-text); text-decoration: underline; text-underline-offset: 2px; }
@media (prefers-reduced-motion: reduce) { .coverage-chevron { transition: none; } }
</style>

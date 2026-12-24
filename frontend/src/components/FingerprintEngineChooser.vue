<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { LoaderCircle } from 'lucide-vue-next'
import type { AppPreferences, FingerprintEngineId } from '../types'
import { api } from '../api'
import { errorMessage } from '../utils'

// 指纹引擎和分词器探测：选中即保存，从下一次测试开始生效。
const emit = defineEmits<{ notify: [message: string]; changed: [engine: FingerprintEngineId] }>()
const engine = ref<FingerprintEngineId>('dubias')
const probe = ref(false)
const loading = ref(true)
const saving = ref(false)
const error = ref('')
const options: { id: FingerprintEngineId; title: string; detail: string }[] = [
  { id: 'dubias', title: 'Dubias', detail: '默认 · 17 个家族、89 个模型，库外模型也会给出「最像」的候选' },
  { id: 'modeltrace', title: 'ModelTrace', detail: '只含 GPT、Claude 两个家族，库外模型直接拒判' },
  { id: 'both', title: '两个都跑', detail: '结果上下并排；请求和费用是单个引擎的两倍' },
]

async function load() {
  loading.value = true
  try { const saved = await api.settings(); engine.value = saved.fingerprint_engine; probe.value = saved.tokenizer_probe; emit('changed', saved.fingerprint_engine) }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function save(patch: Partial<AppPreferences>, message: string) {
  if (saving.value) return
  const before = { engine: engine.value, probe: probe.value }
  if (patch.fingerprint_engine) engine.value = patch.fingerprint_engine
  if (patch.tokenizer_probe !== undefined) probe.value = patch.tokenizer_probe
  saving.value = true; error.value = ''
  try {
    const saved = await api.saveSettings(patch)
    engine.value = saved.fingerprint_engine; probe.value = saved.tokenizer_probe
    emit('changed', saved.fingerprint_engine); emit('notify', message)
  } catch (e) { engine.value = before.engine; probe.value = before.probe; error.value = errorMessage(e) }
  finally { saving.value = false }
}
onMounted(load)
</script>

<template>
  <section class="panel engine-chooser" aria-label="测试使用的指纹引擎">
    <div class="panel-heading"><h2>测试用哪个指纹引擎<LoaderCircle v-if="saving || loading" :size="15" class="spin" /></h2><span class="small muted">选中即保存，下一次测试开始生效</span></div>
    <div class="section-body">
      <div class="engine-options" role="radiogroup" aria-label="指纹引擎">
        <label v-for="option in options" :key="option.id" class="engine-option" :class="{ selected: engine === option.id }">
          <input type="radio" name="fingerprint-engine" :value="option.id" :checked="engine === option.id" :disabled="saving || loading" @change="save({ fingerprint_engine: option.id }, `已切换为 ${option.title}，下一次测试开始生效。`)" />
          <span><strong>{{ option.title }}</strong><small>{{ option.detail }}</small></span>
        </label>
      </div>
      <label class="check-row probe-row"><input type="checkbox" :checked="probe" :disabled="saving || loading" @change="save({ tokenizer_probe: ($event.target as HTMLInputElement).checked }, ($event.target as HTMLInputElement).checked ? '已开启分词器探测。' : '已关闭分词器探测。')" />分词器探测<span class="small muted">每次另发约 12 条短请求，核对上游分词器是否与所填模型相符；只作参考，不影响排名</span></label>
      <p class="small muted">两个引擎出的题不同，不能共用同一组回答。已完成的报告保留当时用的引擎和数据版本。</p>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
    </div>
  </section>
</template>

<style scoped>
.engine-chooser { margin-bottom: 24px; }
.engine-chooser h2 { display: flex; align-items: center; gap: 8px; }
.engine-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
.engine-option { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px; border: 1px solid var(--border); border-radius: 8px; cursor: pointer; transition: border-color .15s, background .15s; }
.engine-option:hover { border-color: var(--primary); }
.engine-option.selected { border-color: var(--primary); background: var(--primary-soft); }
.engine-option input { margin-top: 3px; accent-color: var(--primary); }
.engine-option span { display: grid; gap: 3px; min-width: 0; }
.engine-option strong { font-size: calc(13px * var(--font-scale, 1)); }
.engine-option small { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); line-height: 1.5; }
.probe-row { flex-wrap: wrap; margin-top: 14px; }
.probe-row .small { flex-basis: 100%; padding-left: 23px; }
.section-body > p { margin-top: 10px; }
</style>

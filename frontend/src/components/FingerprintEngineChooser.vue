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
const loaded = ref(false)
const saving = ref(false)
const error = ref('')
const options: { id: FingerprintEngineId; title: string; detail: string }[] = [
  { id: 'dubias', title: 'Dubias', detail: '默认 · 库内最像。样本不完整时可能只给部分排名。' },
  { id: 'modeltrace', title: 'ModelTrace', detail: '检查参考分布；未过匹配阈值时拒判。' },
  { id: 'both', title: '双引擎', detail: '独立采样，分栏判读。两组最多 12 次挑战请求。' },
]

async function load() {
  loading.value = true; error.value = ''
  try { const saved = await api.settings(); loaded.value = true; engine.value = saved.fingerprint_engine; probe.value = saved.tokenizer_probe; emit('changed', saved.fingerprint_engine) }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function save(patch: Partial<AppPreferences>, message: string) {
  if (saving.value || !loaded.value) return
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
    <div class="panel-heading"><h2>指纹引擎<LoaderCircle v-if="saving || loading" :size="15" class="spin" /></h2><span class="small muted">选中即保存，下一次测试开始生效</span></div>
    <div class="section-body">
      <div class="engine-options" role="radiogroup" aria-label="指纹引擎">
        <label v-for="option in options" :key="option.id" class="engine-option" :class="{ selected: loaded && engine === option.id }">
          <input type="radio" name="fingerprint-engine" :value="option.id" :checked="loaded && engine === option.id" :disabled="saving || !loaded" @change="save({ fingerprint_engine: option.id }, `已切换为 ${option.title}，下一次测试开始生效。`)" />
          <span><strong>{{ option.title }}</strong><small>{{ option.detail }}</small></span>
        </label>
      </div>
      <p class="small muted">每个引擎先采 3 份，有效样本不足才逐条补采，最多 6 次。低置信度不触发补采；历史报告保留原引擎和版本。</p>
      <div v-if="error" class="alert error" role="alert">{{ error }}<button v-if="!loaded" class="text-button" :disabled="loading" @click="load">重试</button></div>
    </div>
    <div class="tokenizer-control">
      <label for="tokenizer-probe" class="check-row"><input id="tokenizer-probe" type="checkbox" :checked="probe" :disabled="saving || !loaded" @change="save({ tokenizer_probe: ($event.target as HTMLInputElement).checked }, ($event.target as HTMLInputElement).checked ? '已开启分词器探测。' : '已关闭分词器探测。')" /><strong>分词器探测</strong></label>
      <p class="small muted">独立核对分词特征，不参与排名。通常另发约 12 次，含重试最多 44 次；部分协议不设输出上限，费用风险请看测试预览。</p>
    </div>
  </section>
</template>

<style scoped>
.engine-chooser { margin-bottom: var(--content-gap, 20px); }
.engine-chooser .panel-heading { flex-wrap: wrap; gap: 10px; }
.engine-chooser h2 { display: flex; align-items: center; gap: 8px; }
.engine-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 210px), 1fr)); gap: 10px; }
.engine-option { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px; border: 1px solid var(--border); border-radius: 8px; cursor: pointer; transition: border-color .15s, background .15s; }
.engine-option:hover { border-color: var(--primary); }
.engine-option.selected { border-color: var(--primary); background: linear-gradient(120deg, var(--primary-soft), var(--surface)); }
.engine-option:focus-within { outline: 3px solid var(--focus); outline-offset: 2px; }
.engine-option input { margin-top: 3px; accent-color: var(--primary); }
.engine-option span { display: grid; gap: 3px; min-width: 0; }
.engine-option strong { font-size: calc(13px * var(--font-scale, 1)); }
.engine-option small { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); line-height: 1.5; }
.tokenizer-control { display: grid; grid-template-columns: auto minmax(0, 1fr); gap: 10px 18px; align-items: start; padding: 16px var(--panel-pad, 20px); border-top: 1px solid var(--border); }
.tokenizer-control .check-row { margin: 0; }
@media (max-width: 630px) { .tokenizer-control { grid-template-columns: 1fr; } }
.section-body > p { margin-top: 10px; }
</style>

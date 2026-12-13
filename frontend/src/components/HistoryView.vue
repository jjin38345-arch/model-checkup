<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ArrowRight, Clock3, FlaskConical, History, LoaderCircle, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { RunSummary, RunDetail, TestResult } from '../types'
import { api } from '../api'
import { categoryComparison, dateTime, errorMessage, isLive, number, runLabels } from '../utils'
const emit = defineEmits<{ open: [id: string]; start: [] }>()
const runs = ref<RunSummary[]>([])
const loading = ref(true)
const error = ref('')
const search = ref('')
const status = ref('')
const selected = ref<string[]>([])
const comparison = ref<RunDetail[]>([])
const comparing = ref(false)
const deleteTarget = ref<RunSummary | null>(null)
const deleting = ref(false)
const deleteError = ref('')
const message = ref('')
function requestDelete(run: RunSummary) {
  if (isLive(run.status) || deleting.value || comparing.value) return
  deleteTarget.value = run; deleteError.value = ''
}
async function deleteRecord() {
  const run = deleteTarget.value
  if (!run || deleting.value) return
  if (isLive(run.status) || runs.value.some(item => item.id === run.id && isLive(item.status))) {
    deleteError.value = '在途任务不能删除，请等待任务结束。'
    return
  }
  deleting.value = true; deleteError.value = ''; message.value = ''
  try {
    await api.deleteRun(run.id)
    selected.value = selected.value.filter(id => id !== run.id)
    if (comparison.value.some(item => item.id === run.id)) comparison.value = []
    runs.value = runs.value.filter(item => item.id !== run.id)
    deleteTarget.value = null
    message.value = '已删除所选测试记录，密钥和指纹库未改动。'
    await load()
  } catch (e) { deleteError.value = errorMessage(e) }
  finally { deleting.value = false }
}
function closeDelete() { if (!deleting.value) { deleteTarget.value = null; deleteError.value = '' } }
const comparisonRows = computed(() => {
  const results: TestResult[] = []
  const labels: string[] = []
  comparison.value.forEach(run => run.models.forEach(model => {
    const label = `${model} · ${dateTime(run.created_at)} · ${run.id.slice(0, 6)}`
    labels.push(label)
    results.push(...run.results.filter(r => r.model === model).map(r => ({ ...r, model: label })))
  }))
  return categoryComparison(results, labels, [...new Set(results.map(r => r.module))])
})
async function compare() {
  if (comparing.value || deleting.value || selected.value.length < 2) return
  comparing.value = true; error.value = ''; comparison.value = []
  try {
    const records = await Promise.all(selected.value.map(id => api.run(id)))
    const basis = (run: RunDetail) => JSON.stringify([run.pack_version, run.scoring_version, run.protocol, run.config.max_output_tokens, run.config.context_size, run.config.repeats])
    if (records.some(run => basis(run) !== basis(records[0]!))) throw new Error('所选记录的题包、评分器、协议或运行参数不同，不能按同一口径直接比较。')
    comparison.value = records
  } catch (e) { error.value = errorMessage(e) }
  finally { comparing.value = false }
}
const filtered = computed(() => runs.value.filter(run => (!status.value || run.status === status.value) && `${run.id} ${run.models.join(' ')}`.toLowerCase().includes(search.value.trim().toLowerCase())).sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime()))
async function load() {
  loading.value = true; error.value = ''
  try {
    runs.value = await api.runs()
    selected.value = selected.value.filter(id => runs.value.some(run => run.id === id && !isLive(run.status)))
    if (comparison.value.some(item => !runs.value.some(run => run.id === item.id))) comparison.value = []
  }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
onMounted(load)
</script>

<template>
  <section class="view"><header class="page-heading"><div><span class="eyebrow">RUN HISTORY</span><h1>测试记录</h1><p>回看每次检测的原始回答、模型对比与评审依据。</p></div><button class="button primary" @click="emit('start')"><FlaskConical :size="17" />新建测试</button></header>
    <div class="history-stats"><div><span class="small-icon"><History :size="18" /></span><span><strong>{{ runs.length }}</strong> 次测试</span></div><div><span class="status-dot" /><span><strong>{{ runs.filter(r => isLive(r.status)).length }}</strong> 正在运行</span></div><span class="muted small push-right">记录保存在本地伴随服务</span></div>
    <div v-if="error" class="alert error" role="alert">{{ error }}<button class="text-button" :disabled="loading || deleting" @click="load">重试</button></div>
    <p v-if="message" class="history-message small accent-text" role="status">{{ message }}</p>
    <section v-if="comparison.length" class="panel section-body"><div class="button-row"><h2>历史同口径对比</h2><button class="text-button push-right" @click="comparison = []">收起</button></div><p class="muted">计分项只比较共同题目；指纹和测速显示结论，N/A 与请求错误不计零分。</p><div class="table-wrap"><table><thead><tr><th>分类 / 共同题数</th><th v-for="row in comparisonRows[0]?.models" :key="row.model">{{ row.model }}</th></tr></thead><tbody><tr v-for="row in comparisonRows" :key="row.module"><td>{{ row.module }} · {{ row.kind === 'observation' ? '观测结果' : `${row.commonCases} / ${row.availableCases}` }}</td><td v-for="model in row.models" :key="model.model"><span v-if="model.score !== null">{{ number(model.score, 1) }}</span><div v-else class="comparison-conclusion"><strong>{{ model.outcome.title }}</strong><small>{{ model.outcome.detail }}</small></div></td></tr></tbody></table></div></section>
    <section class="panel"><div class="history-filters"><button class="button" :disabled="selected.length < 2 || comparing || deleting || loading" @click="compare">{{ comparing ? '读取中…' : `对比所选 (${selected.length}/3)` }}</button><div class="search-input"><Search :size="16" /><input v-model="search" aria-label="搜索测试记录" placeholder="搜索模型名称或记录 ID…" /></div><select v-model="status" aria-label="按运行状态筛选"><option value="">全部状态</option><option v-for="(label, value) in runLabels" :key="value" :value="value">{{ label }}</option></select><button class="button" :disabled="loading || deleting || comparing" @click="load"><RefreshCw :size="16" :class="{ spin: loading }" />刷新</button></div>
      <div v-if="loading && !runs.length" class="empty-state"><LoaderCircle :size="24" class="spin" /><p>正在读取测试记录…</p></div>
      <div v-else-if="!runs.length" class="empty-state"><span class="empty-icon"><Clock3 :size="28" /></span><h3>第一份检测报告，从这里开始</h3><p>选择多个模型进行测试，结果将自动保存在此处。</p><button class="button primary" @click="emit('start')">开始测试<ArrowRight :size="16" /></button></div>
      <div v-else class="table-wrap"><table class="history-table"><thead><tr><th>选择</th><th>创建时间 / 记录</th><th>参与模型</th><th>状态</th><th>完成情况</th><th class="align-right">操作</th></tr></thead><tbody><tr v-for="run in filtered" :key="run.id"><td><input v-model="selected" type="checkbox" :value="run.id" :aria-label="`选择记录 ${run.id} 进行对比`" :disabled="deleting || comparing || loading || isLive(run.status) || (selected.length >= 3 && !selected.includes(run.id))" /></td><td><strong>{{ dateTime(run.created_at) }}</strong><span class="cell-sub mono">{{ run.id.slice(0, 12) }}</span></td><td><div class="history-models"><span v-for="model in run.models.slice(0, 3)" :key="model" class="model-name mono">{{ model }}</span><span v-if="run.models.length > 3" class="small muted">另 {{ run.models.length - 3 }} 个模型</span></div></td><td><span class="badge" :class="run.status"><span v-if="isLive(run.status)" class="status-dot" />{{ runLabels[run.status] }}</span></td><td class="mono">{{ run.completed }} <span class="muted">/ {{ run.total }}</span></td><td class="align-right"><div class="history-actions"><button class="text-button" :aria-label="`查看 ${run.id} 检测结果`" @click="emit('open', run.id)">查看结果<ArrowRight :size="15" /></button><button class="text-button danger-text" :disabled="isLive(run.status) || deleting || comparing || loading" :title="isLive(run.status) ? '在途任务不能删除' : '仅删除此条测试记录'" :aria-label="`删除测试记录 ${run.id}`" @click="requestDelete(run)"><Trash2 :size="14" />删除</button></div><span v-if="isLive(run.status)" class="cell-sub">在途任务不可删除</span></td></tr><tr v-if="!filtered.length"><td colspan="6" class="empty-line">没有匹配记录，请调整搜索或筛选条件。</td></tr></tbody></table></div>
      <div v-if="runs.length" class="panel-footer"><span class="small muted">共 {{ filtered.length }} 条记录 · 点击查看结果，可导出 JSON 或 CSV。</span></div>
    </section>
    <ModalDialog v-if="deleteTarget" title="删除这条测试记录？" :busy="deleting" @close="closeDelete">
      <p>将删除本条记录及其结果，无法撤销。不会删除 API 密钥、指纹库或其他测试记录。</p>
      <dl class="confirmation-list"><div><dt>创建时间</dt><dd>{{ dateTime(deleteTarget.created_at) }}</dd></div><div><dt>模型</dt><dd>{{ deleteTarget.models.join('、') }}</dd></div><div><dt>记录</dt><dd class="mono">{{ deleteTarget.id }}</dd></div></dl>
      <div v-if="deleteError" class="alert error" role="alert">{{ deleteError }}</div>
      <template #footer><button class="button" :disabled="deleting" @click="closeDelete">取消</button><button class="button danger" :disabled="deleting || isLive(deleteTarget.status)" @click="deleteRecord"><LoaderCircle v-if="deleting" :size="16" class="spin" />确认删除</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.history-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 10px 16px; }
.history-message { margin-bottom: 14px; }
.history-table th:first-child { min-width: 64px; }
</style>

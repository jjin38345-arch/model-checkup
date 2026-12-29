<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { AlertCircle, ArrowDownToLine, CheckCircle2, Copy, Database, Fingerprint, History, LoaderCircle, RefreshCw, Repeat2, Trash2, Upload } from 'lucide-vue-next'
import type { FingerprintEngineId, FingerprintStatus, UpdateCheck } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, number } from '../utils'
import DubiasLibrary from './DubiasLibrary.vue'
import FingerprintEngineChooser from './FingerprintEngineChooser.vue'
import ModalDialog from './ModalDialog.vue'
import ModelCoverage from './ModelCoverage.vue'

const emit = defineEmits<{ notify: [message: string]; openSettings: [] }>()
const data = ref<FingerprintStatus | null>(null)
const selectedEngine = ref<FingerprintEngineId>()
const loading = ref(true)
const busy = ref(false)
const checking = ref(false)
const error = ref('')
const checkError = ref('')
const check = ref<UpdateCheck | null>(null)
const confirmation = ref<'update' | 'activate' | 'delete' | 'import' | null>(null)
const targetVersion = ref('')
const selectedVersion = ref('')
const commitInput = ref('')
const targetCommit = ref<string | null>(null)
const fileInput = ref<HTMLInputElement>()
const importData = ref<Record<string, unknown> | null>(null)
const fileName = ref('')
const fileSize = ref(0)
const activeVersion = computed(() => data.value?.versions.find(version => version.id === data.value?.active))
const target = computed(() => data.value?.versions.find(version => version.id === targetVersion.value))
const validCommit = computed(() => /^[a-f\d]{40}$/i.test(commitInput.value.trim()))
const exportUrl = computed(() => `/api/fingerprints/export?version=${encodeURIComponent(selectedVersion.value)}`)
const shortId = (value?: string | null) => value ? value.length > 12 ? `${value.slice(0, 12)}…` : value : '未记录'
function sourceKind(source?: string, origin?: string) {
  if (origin === 'bundled') return '内置'
  if (origin === 'offline-declared') return '离线'
  return origin === 'github' || source?.startsWith('https://github.com/') ? 'GitHub' : '离线'
}
function setData(value: FingerprintStatus) {
  data.value = value
  if (!value.versions.some(version => version.id === selectedVersion.value)) selectedVersion.value = value.active || value.versions[0]?.id || ''
}
async function load() {
  if (busy.value) return
  loading.value = true; error.value = ''
  try { setData(await api.fingerprints()) }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function checkUpdates() {
  if (checking.value || busy.value) return
  checking.value = true; checkError.value = ''; check.value = null
  try { check.value = await api.checkFingerprints() }
  catch (e) { checkError.value = errorMessage(e) }
  finally { checking.value = false }
}
function confirmUpdate(commit: string | null) {
  targetCommit.value = commit; error.value = ''; confirmation.value = 'update'
}
function confirmVersion(action: 'activate' | 'delete', id: string) {
  targetVersion.value = id; error.value = ''; confirmation.value = action
}
async function chooseFile(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]; input.value = ''
  if (!file || busy.value || checking.value) return
  error.value = ''
  try {
    busy.value = true
    if (file.size > 23 * 1024 * 1024) throw new Error('文件超过 23 MiB，请选择较小的指纹 JSON 数据包。')
    const parsed: unknown = JSON.parse((await file.text()).replace(/^\uFEFF/, ''))
    if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') throw new Error('指纹文件必须是 JSON 对象。')
    importData.value = parsed as Record<string, unknown>; fileName.value = file.name; fileSize.value = file.size; confirmation.value = 'import'
  } catch (e) { importData.value = null; error.value = e instanceof SyntaxError ? '文件不是有效的 JSON，请检查后重试。' : errorMessage(e) }
  finally { busy.value = false }
}
function closeConfirmation() {
  if (busy.value) return
  confirmation.value = null; importData.value = null; error.value = ''
}
async function apply() {
  if (busy.value || !confirmation.value) return
  const action = confirmation.value
  busy.value = true; error.value = ''
  try {
    if (action === 'update') {
      if (!targetCommit.value || !/^[a-f\d]{40}$/i.test(targetCommit.value)) throw new Error('缺少有效的 40 位提交编号，请重新检查更新或指定提交。')
      setData(await api.updateFingerprints(targetCommit.value))
    } else if (action === 'activate') {
      if (!target.value || target.value.id === data.value?.active) throw new Error('该版本已激活或不再存在，请刷新后重试。')
      setData(await api.activateFingerprint(targetVersion.value))
    } else if (action === 'delete') {
      if (!target.value || target.value.id === data.value?.active || target.value.in_use || !target.value.can_delete) throw new Error('该版本正在使用或受到保护，不能删除。')
      setData(await api.deleteFingerprint(targetVersion.value))
    } else if (importData.value) setData(await api.importFingerprints(importData.value))
    else return
    if (action !== 'delete') selectedVersion.value = data.value?.active || selectedVersion.value
    check.value = null; confirmation.value = null; importData.value = null
    emit('notify', action === 'delete' ? '已删除所选指纹版本，测试记录未删除。' : '指纹数据版本已切换，历史测试保留原版本标记。')
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
async function copy(value: string) {
  try { await navigator.clipboard.writeText(value); emit('notify', '已复制版本信息。') }
  catch { emit('notify', '复制失败，请展开详情手动复制。') }
}
onMounted(load)
</script>

<template>
  <section class="view">
    <header class="page-heading"><div><span class="eyebrow">FINGERPRINT LIBRARY</span><h1>指纹库</h1><p>这里只比较与参考库的相似程度，不能证明模型身份。联网检查和安装均由你主动发起。</p></div></header>
    <FingerprintEngineChooser @notify="emit('notify', $event)" @changed="selectedEngine = $event" />
    <div class="library-grid">
      <DubiasLibrary :engine="selectedEngine" @notify="emit('notify', $event)" @open-settings="emit('openSettings')" />
      <section class="panel library-column trace-library" aria-label="ModelTrace 指纹库">
        <header class="modeltrace-heading">
          <div><h2>ModelTrace <span v-if="selectedEngine && selectedEngine !== 'dubias'" class="badge success">使用中</span></h2><p class="small muted">分布匹配 · 未达到阈值时拒判</p></div>
          <button class="button small-button" :disabled="checking || busy || loading" @click="checkUpdates"><LoaderCircle v-if="checking" class="spin" :size="16" /><RefreshCw v-else :size="16" />{{ checking ? '正在检查…' : '检查更新' }}</button>
        </header>
    <div v-if="error && !confirmation" class="alert error" role="alert">{{ error }}<button v-if="!data" class="text-button" @click="load">重试</button></div>
    <div v-if="loading && !data" class="panel empty-state"><LoaderCircle :size="25" class="spin" /><p>正在读取本地指纹数据…</p></div>
    <div v-if="check || checkError" class="update-check" :class="{ available: check?.status === 'available', 'check-failed': checkError || check?.status === 'error' }" :role="checkError || check?.status === 'error' ? 'alert' : 'status'">
      <AlertCircle v-if="checkError || check?.status === 'error'" :size="22" /><ArrowDownToLine v-else-if="check?.status === 'available'" :size="22" /><CheckCircle2 v-else :size="22" />
      <div><strong>{{ checkError || check?.status === 'error' ? '检查失败' : check?.status === 'available' ? '发现数据更新' : '已是最新数据' }}</strong><p>{{ checkError || check?.message }}</p><span v-if="check && check.status !== 'error'" class="small mono">当前 {{ shortId(check.current) }}<template v-if="check.commit"> → {{ shortId(check.commit) }}</template></span></div>
      <button v-if="checkError || check?.status === 'error'" class="button push-right" @click="emit('openSettings')">更新网络设置</button>
      <button v-else-if="check?.status === 'available' && check.commit" class="button primary push-right" :disabled="busy || checking" @click="confirmUpdate(check.commit)">确认安装…</button>
    </div>
    <template v-if="data">
      <section class="panel fingerprint-current"><div class="fingerprint-emblem"><Fingerprint :size="30" /></div><div class="fingerprint-current-info"><span class="small muted">当前激活版本</span><h2 class="mono">{{ data.active ? shortId(activeVersion?.commit || data.active) : '尚无激活版本' }}</h2><p>{{ sourceKind(activeVersion?.source || data.source, activeVersion?.origin) }}<template v-if="activeVersion"> · {{ dateTime(activeVersion.created_at) }} · {{ number(activeVersion.models) }} 个模型</template></p></div><span v-if="data.active" class="badge success">已激活</span><button class="icon-button" :disabled="loading || busy || checking" aria-label="刷新本地指纹状态" @click="load"><RefreshCw :size="16" :class="{ spin: loading }" /></button></section>
      <dl class="engine-notes small">
        <div><dt>有效样本</dt><dd>每份须达到该题最低有效整数数目，最多取 3 份。全部无效时无法归因。</dd></div>
        <div><dt>补采与拒判</dt><dd>只补无效或缺失样本。未过绝对权重和双优势阈值时，不把首位候选当作匹配。</dd></div>
      </dl>
      <details class="panel library-details"><summary><Database :size="16" />模型覆盖与判读边界 <span class="count">{{ data.coverage.length }}</span></summary><div class="section-body"><p class="small muted">相似度不是真伪概率，不能单独证明模型身份。覆盖或证据不足时应保留未知结论。</p><ModelCoverage :models="data.coverage" :note="data.note" /></div></details>
      <div class="button-row import-row">
        <input ref="fileInput" class="visually-hidden" type="file" accept=".json,application/json" aria-label="选择离线指纹 JSON 文件" @change="chooseFile" />
        <button class="button small-button" :disabled="busy || checking || loading" @click="fileInput?.click()"><Upload :size="16" />导入离线包</button>
      </div>
      <section class="panel version-panel">
        <div class="panel-heading"><h2><History :size="17" />本地版本 <span class="count">{{ data.versions.length }}</span></h2><span class="small muted">切换仅影响后续测试</span></div>
        <div class="version-export"><label for="fingerprint-export-version">导出版本</label><select id="fingerprint-export-version" v-model="selectedVersion" :disabled="busy || !data.versions.length"><option v-for="version in data.versions" :key="version.id" :value="version.id">{{ shortId(version.commit || version.id) }} · {{ sourceKind(version.source, version.origin) }}{{ version.id === data.active ? ' · 当前' : '' }}</option></select><a v-if="selectedVersion" class="button" :href="exportUrl" download="modeltrace-offline-bundle.json"><ArrowDownToLine :size="15" />导出所选</a></div>
        <p v-if="data.versions.length === 1" class="single-version field-hint">仅有一个版本。导入或更新另一个版本后，才能切换。</p>
        <div class="table-wrap" tabindex="0" role="region" aria-label="ModelTrace 本地版本"><table class="versions-table"><thead><tr><th>版本 / 保存时间</th><th>来源 / 模型数</th><th class="align-right">操作</th></tr></thead><tbody>
          <tr v-for="version in data.versions" :key="version.id">
            <td><div class="button-row"><strong class="mono">{{ shortId(version.commit || version.id) }}</strong><span v-if="version.id === data.active" class="badge success">当前</span></div><span class="cell-sub">{{ dateTime(version.created_at) }}</span><details class="version-details"><summary>版本详情</summary><dl><div><dt>ID</dt><dd class="mono">{{ version.id }} <button class="icon-button" aria-label="复制版本 ID" @click="copy(version.id)"><Copy :size="13" /></button></dd></div><div v-if="version.commit"><dt>Commit</dt><dd class="mono">{{ version.commit }} <button class="icon-button" aria-label="复制提交编号" @click="copy(version.commit)"><Copy :size="13" /></button></dd></div><div v-if="version.sha256"><dt>SHA-256</dt><dd class="mono">{{ version.sha256 }} <button class="icon-button" aria-label="复制 SHA-256" @click="copy(version.sha256)"><Copy :size="13" /></button></dd></div><div><dt>来源</dt><dd>{{ version.origin || version.source }}</dd></div><div><dt>关联报告</dt><dd>{{ version.report_count }}</dd></div></dl></details></td>
            <td>{{ sourceKind(version.source, version.origin) }}<span class="cell-sub">{{ number(version.models) }} 个模型</span></td>
            <td class="align-right"><div class="version-actions"><button v-if="version.id !== data.active" class="text-button" :disabled="busy || checking || loading" @click="confirmVersion('activate', version.id)"><Repeat2 :size="14" />切换</button><button class="text-button danger-text" :disabled="busy || checking || loading || version.id === data.active || version.in_use || !version.can_delete" :aria-label="`删除版本 ${shortId(version.id)}`" @click="confirmVersion('delete', version.id)"><Trash2 :size="14" />删除</button></div><span v-if="version.id === data.active" class="cell-sub">当前版本不可删除</span><span v-else-if="version.in_use" class="cell-sub">运行任务正在使用</span><span v-else-if="!version.can_delete" class="cell-sub">受保护版本不可删除</span><span v-else-if="version.report_count" class="cell-sub">关联 {{ version.report_count }} 份历史报告</span></td>
          </tr><tr v-if="!data.versions.length"><td colspan="3" class="empty-line">暂无本地版本，可离线导入或手动检查更新。</td></tr>
        </tbody></table></div>
      </section>

    </template>
    <details class="panel library-details"><summary>高级：指定提交安装</summary><div class="section-body"><label for="fingerprint-commit">GitHub 提交编号</label><div class="input-action"><input id="fingerprint-commit" v-model="commitInput" class="mono" placeholder="40 位十六进制 commit" maxlength="40" spellcheck="false" :disabled="busy || checking" /><button class="button" :disabled="!validCommit || busy || checking || loading" @click="confirmUpdate(commitInput.trim())">安装此提交…</button></div><p class="field-hint">仅从已配置的数据源安装，不接受任意 URL；验证失败保留旧版。</p><p v-if="commitInput && !validCommit" class="field-error">请输入完整的 40 位十六进制提交编号。</p></div></details>
      </section>
    </div>
    <ModalDialog v-if="confirmation" :title="confirmation === 'update' ? '确认安装指纹数据' : confirmation === 'activate' ? '确认切换版本' : confirmation === 'delete' ? '删除指纹版本？' : '确认离线导入'" :busy="busy" @close="closeConfirmation">
      <template v-if="confirmation === 'update'"><p>确认后连接配置的数据源，仅安装指定提交，不自动追踪后续更新。</p><p class="version-preview mono">{{ targetCommit }}</p><p class="field-hint">只更新数据，不下载或执行测试代码。验证失败保留原激活版本。</p></template>
      <template v-else-if="confirmation === 'activate'"><p>激活所选本地版本，不联网。历史测试仍保留其运行时版本标记。</p><p class="version-preview mono">{{ targetVersion }}</p></template>
      <template v-else-if="confirmation === 'delete'"><p>只删除所选指纹数据版本，不删除密钥或测试记录。此操作不可撤销。</p><p class="version-preview mono">{{ targetVersion }}</p><div v-if="target?.report_count" class="alert warning">该版本关联 {{ target.report_count }} 份历史报告。报告保留，但将无法再使用此本地版本复测。</div></template>
      <template v-else><p>校验后导入本地 JSON，不执行文件中的代码。</p><dl class="confirmation-list"><div><dt>文件</dt><dd>{{ fileName }}</dd></div><div><dt>大小</dt><dd>{{ number(fileSize / 1024, 1) }} KB</dd></div></dl><div class="alert warning">只导入可信数据包，校验失败不会替换当前版本。</div></template>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div><template #footer><button class="button" :disabled="busy" @click="closeConfirmation">取消</button><button class="button" :class="confirmation === 'delete' ? 'danger' : 'primary'" :disabled="busy" @click="apply"><LoaderCircle v-if="busy" class="spin" :size="16" />{{ confirmation === 'update' ? '确认安装' : confirmation === 'activate' ? '确认切换' : confirmation === 'delete' ? '确认删除' : '校验并导入' }}</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.library-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 460px), 1fr)); gap: var(--content-gap, 20px); align-items: start; }
.library-grid :deep(.library-column) { display: grid; grid-template-columns: minmax(0, 1fr); align-items: start; gap: 14px; padding: var(--panel-pad, 20px); overflow-wrap: anywhere; }
.library-grid :deep(.library-column > .panel) { box-shadow: none; margin: 0; }
.library-grid :deep(.library-column .fingerprint-current) { flex-wrap: wrap; gap: 10px; background: linear-gradient(115deg, var(--primary-soft), var(--surface-subtle)); padding: 14px; border: 0; }
.library-grid :deep(.fingerprint-current > .badge) { margin-left: 0; }
.library-grid :deep(.fingerprint-current-info) { flex: 1 1 160px; }
.library-grid :deep(.fingerprint-current-info h2) { font-size: calc(15px * var(--font-scale, 1)); }
.library-grid :deep(.fingerprint-emblem) { width: 42px; height: 42px; background: var(--surface); }
.library-grid :deep(.engine-notes) { margin: 0; display: grid; gap: 8px; }
.library-grid :deep(.engine-notes div) { display: grid; grid-template-columns: minmax(68px, .29fr) minmax(0, 1fr); gap: 10px; }
.library-grid :deep(.engine-notes dt) { font-weight: 600; }
.library-grid :deep(.engine-notes dd) { margin: 0; color: var(--muted); line-height: 1.6; }
.library-grid :deep(.update-check), .library-grid :deep(.panel-heading) { margin: 0; gap: 10px; flex-wrap: wrap; }
.library-grid :deep(.table-wrap) { max-width: 100%; }
.library-grid :deep(th), .library-grid :deep(td) { padding: 10px; }
.library-grid :deep(.library-details summary) { cursor: pointer; }
.library-grid :deep(.library-details > summary::after) { content: "+"; margin-left: auto; font-weight: 650; color: var(--primary-text); }
.library-grid :deep(.library-details[open] > summary::after) { content: "−"; }
.modeltrace-heading { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.input-action { flex-wrap: wrap; }
.import-row { justify-content: flex-end; }
.modeltrace-heading h2 { display: flex; align-items: center; gap: 8px; }
.modeltrace-heading h2 { font-size: calc(16px * var(--font-scale, 1)); }
.check-failed { border-color: var(--danger); background: var(--danger-soft); }
.check-failed > svg, .check-failed strong { color: var(--danger); }
.version-panel { margin-bottom: 18px; }
.version-export { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; padding: 16px 20px; }
.version-export label { margin: 0; }
.version-export select { min-width: 0; flex: 1 1 140px; max-width: 100%; }
.single-version { margin: 0; padding: 0 20px 14px; }
.versions-table td { vertical-align: top; }
.versions-table td:first-child { width: 43%; }
.version-actions { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 16px; }
.version-details { margin-top: 8px; max-width: 480px; }
.version-details summary { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); }
.version-details dl { margin: 8px 0 0; }
.version-details dl > div { margin: 6px 0; }
.version-details dt { color: var(--muted); font-size: calc(10px * var(--font-scale, 1)); }
.version-details dd { margin: 0; overflow-wrap: anywhere; font-size: calc(11px * var(--font-scale, 1)); }
.version-details .icon-button { width: 24px; height: 24px; }
.library-details { margin-top: 14px; }
.library-details > summary { display: flex; align-items: center; gap: 9px; padding: 16px 20px; font-size: calc(12px * var(--font-scale, 1)); }
.library-details[open] > summary { border-bottom: 1px solid var(--border); }
@media (max-width: 560px) {
  .version-export { padding: 16px; }
  .version-export label { flex-basis: 100%; }
  .version-export select { width: 100%; flex-basis: 100%; max-width: none; }
  .input-action { flex-wrap: wrap; }
  .versions-table { min-width: 500px; }
}
</style>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { AlertCircle, ArrowDownToLine, CheckCircle2, Database, Fingerprint, LoaderCircle, RefreshCw, Repeat2, Trash2 } from 'lucide-vue-next'
import type { DubiasCheck, FingerprintEngineId, FingerprintStatus } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, number } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ModelCoverage from './ModelCoverage.vue'

// Dubias 指纹库：程序内置一份；在线更新只下载数据（bundle.json + 检测器），校验并自检通过后才启用。
const props = defineProps<{ engine?: FingerprintEngineId }>()
const emit = defineEmits<{ notify: [message: string]; openSettings: [] }>()
const data = ref<FingerprintStatus | null>(null)
const loading = ref(true)
const busy = ref(false)
const checking = ref(false)
const error = ref('')
const check = ref<DubiasCheck | null>(null)
const confirmation = ref<'update' | 'activate' | 'delete' | null>(null)
const targetVersion = ref('')
const active = computed(() => data.value?.versions.find(version => version.id === data.value?.active))
const target = computed(() => data.value?.versions.find(version => version.id === targetVersion.value))
const shortId = (value?: string | null) => value ? `${value.slice(0, 15)}…` : '未记录'
const origin = (value?: string) => value === 'bundled' ? '程序内置' : '在线更新'

async function load() {
  loading.value = true; error.value = ''
  try { data.value = await api.dubias() }
  catch (e) { error.value = errorMessage(e) }
  finally { loading.value = false }
}
async function checkUpdates() {
  if (checking.value || busy.value) return
  checking.value = true; check.value = null; error.value = ''
  try { check.value = await api.checkDubias() }
  catch (e) { error.value = errorMessage(e) }
  finally { checking.value = false }
}
function confirmVersion(action: 'activate' | 'delete', id: string) {
  targetVersion.value = id; error.value = ''; confirmation.value = action
}
function close() {
  if (!busy.value) { confirmation.value = null; error.value = '' }
}
async function apply() {
  if (busy.value || !confirmation.value) return
  const action = confirmation.value
  busy.value = true; error.value = ''
  try {
    if (action === 'update') data.value = await api.updateDubias()
    else if (action === 'activate') data.value = await api.activateDubias(targetVersion.value)
    else data.value = await api.deleteDubias(targetVersion.value)
    confirmation.value = null; check.value = null
    emit('notify', action === 'delete' ? '已删除所选 Dubias 版本，测试记录未删除。' : 'Dubias 指纹数据已切换，历史测试保留原版本标记。')
  } catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
onMounted(load)
</script>

<template>
  <section class="panel library-column dubias-library" aria-label="Dubias 指纹库">
    <div class="library-heading">
      <div><h2>Dubias <span v-if="props.engine && props.engine !== 'modeltrace'" class="badge success">使用中</span></h2><p class="small muted">库内排名 · 数据来自 Ikaleio/dubias</p></div>
      <button class="button small-button" :disabled="checking || busy || loading" @click="checkUpdates"><LoaderCircle v-if="checking" class="spin" :size="16" /><RefreshCw v-else :size="16" />{{ checking ? '正在检查…' : '检查更新' }}</button>
    </div>
    <div v-if="error && !confirmation" class="alert error" role="alert">{{ error }}<button v-if="!data" class="text-button" @click="load">重试</button></div>
    <div v-if="check" class="update-check" :class="{ available: check.status === 'available', 'check-failed': check.status === 'error' }" :role="check.status === 'error' ? 'alert' : 'status'">
      <AlertCircle v-if="check.status === 'error'" :size="22" /><ArrowDownToLine v-else-if="check.status === 'available'" :size="22" /><CheckCircle2 v-else :size="22" />
      <div><strong>{{ check.status === 'error' ? '检查失败' : check.status === 'available' ? '发现数据更新' : '已是最新数据' }}</strong><p>{{ check.message }}</p></div>
      <button v-if="check.status === 'error'" class="button push-right" @click="emit('openSettings')">更新网络设置</button>
      <button v-else-if="check.status === 'available'" class="button primary push-right" :disabled="busy" @click="confirmation = 'update'">确认安装…</button>
    </div>
    <div v-if="loading && !data" class="panel empty-state"><LoaderCircle :size="25" class="spin" /><p>正在读取 Dubias 指纹数据…</p></div>
    <template v-if="data">
      <section class="panel fingerprint-current">
        <div class="fingerprint-emblem"><Fingerprint :size="30" /></div>
        <div class="fingerprint-current-info"><span class="small muted">当前激活版本</span><h2>{{ (active?.built_at || '').slice(0, 10) || '日期未记录' }} · {{ number(active?.models ?? data.coverage.length) }} 个模型</h2><p>{{ origin(active?.origin) }} · <span class="mono">{{ shortId(data.active) }}</span></p></div>
        <span v-if="data.active" class="badge success">已激活</span>
        <button class="icon-button" :disabled="loading || busy || checking" aria-label="刷新 Dubias 状态" @click="load"><RefreshCw :size="16" :class="{ spin: loading }" /></button>
      </section>
      <dl class="engine-notes small">
        <div><dt>有效样本</dt><dd>目标 3 份。有效回答不足时可能只给部分排名，不提供完整置信度。</dd></div>
        <div><dt>补采与拒判</dt><dd>最多追加 3 次；样本不足或数字序列异常时可能不给排名。只看库内最像，不作身份认证。</dd></div>
      </dl>
      <details class="panel library-details dubias-coverage"><summary><span class="coverage-title"><Database :size="16" />模型覆盖与判读边界 <span class="count">{{ data.coverage.length }}</span></span></summary><div class="section-body"><p class="small muted">相似度仅用于库内比较，不是真伪概率；覆盖或证据不足时应保留未知结论。家族徽标显示整库计数，下方名单只做展示分组。</p><div v-if="data.families?.length" class="family-chips" aria-label="覆盖的模型家族"><span v-for="family in data.families" :key="family.name" class="chip">{{ family.name }} <small>{{ family.count }}</small></span></div><ModelCoverage :models="data.coverage" /></div></details>
      <section v-if="data.versions.length > 1" class="panel">
        <div class="panel-heading"><h2>本地版本 <span class="count">{{ data.versions.length }}</span></h2></div>
        <div class="table-wrap" tabindex="0" role="region" aria-label="Dubias 本地版本"><table><thead><tr><th>数据日期</th><th>模型数</th><th>来源</th><th>关联报告</th><th></th></tr></thead><tbody>
          <tr v-for="version in data.versions" :key="version.id">
            <td>{{ (version.built_at || '').slice(0, 10) }}<span v-if="version.id === data.active" class="badge success">激活</span></td>
            <td>{{ number(version.models) }}</td><td>{{ origin(version.origin) }} · {{ dateTime(version.created_at) }}</td><td>{{ version.report_count }}</td>
            <td class="row-actions">
              <button v-if="version.id !== data.active" class="button small" :disabled="busy || checking || loading" @click="confirmVersion('activate', version.id)"><Repeat2 :size="14" />启用</button>
              <button v-if="version.can_delete" class="button small danger" :disabled="busy || checking || loading || version.in_use || version.id === data.active" @click="confirmVersion('delete', version.id)"><Trash2 :size="14" />删除</button>
            </td>
          </tr>
        </tbody></table></div>
      </section>

      <p class="small muted note dubias-interpretation">{{ data.note }}</p>
    </template>
    <ModalDialog v-if="confirmation" :title="confirmation === 'update' ? '确认安装 Dubias 数据' : confirmation === 'activate' ? '确认切换版本' : '删除指纹版本？'" :busy="busy" @close="close">
      <template v-if="confirmation === 'update'"><p>从 jsDelivr 及其国内镜像下载最新数据（约 5 MB），校验 SHA-256 并离线自检后才启用；失败时保留当前版本。</p><p class="field-hint">只更新数据，不下载或执行任何代码。</p></template>
      <template v-else-if="confirmation === 'activate'"><p>启用所选本地版本，不联网。历史测试保留原版本标记。</p><p class="version-preview mono">{{ targetVersion }}</p></template>
      <template v-else><p>只删除所选指纹数据版本，不删除测试记录。此操作不可撤销。</p><p class="version-preview mono">{{ targetVersion }}</p><div v-if="target?.report_count" class="alert warning">该版本关联 {{ target.report_count }} 份历史报告，删除后无法再用这个版本补测。</div></template>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <template #footer><button class="button" :disabled="busy" @click="close">取消</button><button class="button" :class="confirmation === 'delete' ? 'danger' : 'primary'" :disabled="busy" @click="apply"><LoaderCircle v-if="busy" class="spin" :size="16" />{{ confirmation === 'update' ? '确认安装' : confirmation === 'activate' ? '确认启用' : '删除' }}</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.dubias-library { min-width: 0; }
.library-heading { display: flex; align-items: flex-start; justify-content: space-between; flex-wrap: wrap; gap: 12px; }
.library-heading h2 { display: flex; align-items: center; gap: 8px; font-size: calc(16px * var(--font-scale, 1)); }
.family-chips { margin-block: 10px; display: flex; flex-wrap: wrap; gap: 6px; }
.chip { padding: 3px 9px; border: 1px solid var(--border); border-radius: 999px; font-size: calc(11px * var(--font-scale, 1)); }
.chip small { color: var(--muted); }
.row-actions { display: flex; flex-wrap: wrap; gap: 6px; justify-content: flex-end; }
.dubias-coverage { border: 1px solid var(--border); border-radius: 14px; background: var(--surface); padding: 0; }
.dubias-coverage > summary { display: flex; align-items: center; gap: 9px; padding: 16px 20px; font-size: calc(12px * var(--font-scale, 1)); cursor: pointer; list-style: none; }
.dubias-coverage > summary::-webkit-details-marker { display: none; }
.dubias-coverage > summary:hover { background: var(--primary-soft); border-radius: 14px; }
.dubias-coverage > summary:focus-visible { outline: 2px solid var(--primary); outline-offset: 2px; }
.dubias-coverage[open] > summary { border-bottom: 1px solid var(--border); border-radius: 14px 14px 0 0; }
.coverage-title { display: inline-flex; align-items: center; gap: 9px; }
.dubias-coverage .section-body { padding: 16px 20px; }
.dubias-interpretation { padding: 0 4px; }
@media (max-width: 560px) { .dubias-coverage > summary { padding: 14px 16px; } .dubias-coverage .section-body { padding: 14px 16px; } }
</style>

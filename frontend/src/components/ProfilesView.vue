<script setup lang="ts">
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { KeyRound, Plus, PencilLine, Play, Trash2, ShieldCheck, LoaderCircle, ArrowUpRight, RefreshCw } from 'lucide-vue-next'
import type { Profile, Protocol } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, maskedCredential } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ProbeDialog from './ProbeDialog.vue'
const props = defineProps<{ profiles: Profile[]; addOnOpen?: boolean }>()
const emit = defineEmits<{ addConsumed: []; changed: []; notify: [message: string]; start: [] }>()
const adding = ref(false)
const editing = ref<Profile | null>(null)
const busy = ref(false)
const error = ref('')
const name = ref('')
const key = ref('')
const baseUrl = ref('')
const protocol = ref<Protocol>('chat')
const removing = ref<Profile | null>(null)
const probing = ref<Profile | null>(null)
const protocols: Record<Protocol, string> = { chat: 'Chat Completions', responses: 'Responses', messages: 'Messages' }
const refreshing = ref('')
const listError = ref<{ id: string; message: string } | null>(null)
let disposed = false
async function refresh(profile: Profile) {
  if (refreshing.value) return
  refreshing.value = profile.id; listError.value = null
  try {
    const result = await api.refreshModels(profile.id, profile.connection_version)
    if (disposed) return
    emit('changed')
    emit('notify', `${profile.name} · 已获取 ${result.models.length} 个模型。`)
  } catch (cause) {
    listError.value = { id: profile.id, message: errorMessage(cause) }
  } finally { refreshing.value = '' }
}
// 浏览器会把保存过的密码自动填进密码框；先设为只读、获得焦点再解除，就不会被自动填入
const keyLocked = ref(true)
const baseUrlError = computed(() => {
  const value = baseUrl.value.trim()
  if (!value) return ''
  try {
    const url = new URL(value)
    if (!/^https?:\/\//i.test(value) || !['https:', 'http:'].includes(url.protocol) || !url.hostname) return '请输入以 https:// 或 http:// 开头的完整服务地址。'
    if (url.username || url.password || url.search || url.hash) return '服务地址不能包含账号密码、查询参数或片段。'
  } catch { return '请输入有效的 Base URL，例如 https://api.example.com/v1。' }
  return ''
})
const canAdd = computed(() => name.value.trim().length > 0 && name.value.trim().length <= 48 && !/[\x00-\x1f\x7f]/.test(name.value) && (editing.value && !key.value.trim() || key.value.trim().length >= 8) && baseUrl.value.trim().length > 0 && !baseUrlError.value)
function closeAdd() { if (busy.value) return; adding.value = false; editing.value = null; key.value = ''; name.value = ''; baseUrl.value = ''; error.value = '' }
function openAdd() { editing.value = null; name.value = ''; baseUrl.value = ''; key.value = ''; protocol.value = 'chat'; error.value = ''; keyLocked.value = true; adding.value = true }
function openEdit(profile: Profile) { editing.value = profile; name.value = profile.name; baseUrl.value = profile.base_url; protocol.value = profile.protocol; key.value = ''; error.value = ''; keyLocked.value = true; adding.value = true }
watch(() => props.addOnOpen, value => {
  if (value) { openAdd(); emit('addConsumed') }
}, { immediate: true })
async function save() {
  if (!canAdd.value || busy.value) return
  busy.value = true; error.value = ''
  const body = { name: name.value.trim(), key: key.value.trim(), protocol: protocol.value, base_url: baseUrl.value.trim() }
  key.value = ''
  try {
    const savedProfile = editing.value ? await api.updateProfile(editing.value.id, body) : await api.addProfile(body)
    const updated = !!editing.value
    adding.value = false; editing.value = null; name.value = ''; baseUrl.value = ''; emit('changed')
    emit('notify', updated ? (savedProfile.model_cache ? '连接已更新，保留原模型列表。' : '连接已更新，可按需获取模型列表。') : '连接已保存，密钥已加密，输入内容已清空。')
  }
  catch (e) { const message = errorMessage(e); error.value = body.key ? message.split(body.key).join('[密钥已隐藏]') : message }
  finally { body.key = ''; busy.value = false }
}
async function remove() {
  if (!removing.value || busy.value) return
  busy.value = true; error.value = ''
  try { await api.deleteProfile(removing.value.id); removing.value = null; emit('changed'); emit('notify', '连接已移除，历史报告仍可查看。') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
onBeforeUnmount(() => { disposed = true; key.value = ''; baseUrl.value = '' })
</script>

<template>
  <section class="view">
    <header class="page-heading">
      <div><span class="eyebrow">CONNECTIONS</span><h1>连接管理</h1><p>每个连接单独保存服务地址、协议、密钥和模型列表。保存不会发出测试请求。</p></div>
      <button class="button primary" @click="openAdd"><Plus :size="17" />添加连接</button>
    </header>
    <div v-if="!profiles.length" class="panel empty-state">
      <span class="empty-icon"><KeyRound :size="28" /></span><h3>连接第一个模型服务</h3>
      <p>填写服务地址与 API 密钥，选择协议。可以手动输入模型 ID，也可以主动获取模型列表。</p>
      <button class="button primary" @click="openAdd"><Plus :size="16" />添加第一个连接</button>
    </div>
    <template v-else>
      <div class="connections-bar"><strong>已保存 {{ profiles.length }} 个连接</strong><button class="text-button" @click="emit('start')">去开始测试<ArrowUpRight :size="15" /></button></div>
      <div class="connection-grid">
        <article v-for="profile in profiles" :key="profile.id" class="panel connection-card">
          <header class="connection-title">
            <span class="small-icon"><KeyRound :size="17" /></span>
            <h2>{{ profile.name }}</h2><span class="badge neutral">{{ protocols[profile.protocol] }}</span>
          </header>
          <p class="profile-address mono muted small">{{ profile.base_url }}</p>
          <div class="connection-data">
            <div><span class="small muted">模型列表</span>
              <strong>{{ profile.model_cache ? `${profile.model_cache.models.length} 个模型` : '未获取' }}</strong>
              <span class="small muted">{{ profile.model_cache ? `更新于 ${dateTime(profile.model_cache.fetched_at)}` : '可手动输入模型 ID' }}</span>
            </div>
            <div><span class="small muted">最近探活</span>
              <template v-if="profile.last_probe"><strong :class="profile.last_probe.ok ? 'good' : 'danger-text'">{{ profile.last_probe.ok ? '连通' : '失败' }}{{ profile.last_probe.total_ms != null ? ` · ${Math.round(profile.last_probe.total_ms)} ms` : '' }}</strong>
                <span class="small muted">{{ dateTime(profile.last_probe.at) }} · {{ profile.last_probe.model }}{{ profile.last_probe.error_kind ? ` · ${profile.last_probe.error_kind}` : '' }}</span>
              </template>
              <strong v-else>未探活</strong>
            </div>
          </div>
          <p class="small muted mono">API Key · {{ maskedCredential(profile.masked) }}</p>
          <p v-if="listError?.id === profile.id" class="field-error" role="alert">{{ listError.message }}</p>
          <div class="connection-actions">
            <button class="button small-button" :disabled="!!refreshing" @click="refresh(profile)"><LoaderCircle v-if="refreshing === profile.id" :size="15" class="spin" /><RefreshCw v-else :size="15" />{{ profile.model_cache ? '刷新模型' : '获取模型' }}</button>
            <button class="button small-button" :disabled="!!refreshing" :aria-label="`测试连接 ${profile.name}`" @click="probing = profile"><Play :size="15" />测试连接</button>
            <div class="button-row push-right">
              <button class="icon-button" :disabled="!!refreshing" :aria-label="`编辑连接 ${profile.name}`" title="编辑连接" @click="openEdit(profile)"><PencilLine :size="17" /></button>
              <button class="icon-button danger-text" :disabled="!!refreshing" :aria-label="`移除连接 ${profile.name}`" title="移除连接" @click="removing = profile; error = ''"><Trash2 :size="17" /></button>
            </div>
          </div>
        </article>
      </div>
    </template>
    <div class="security-note muted small"><ShieldCheck :size="17" /><span>密钥在本地加密保存，列表只显示脱敏值。仅主动获取或刷新时更新模型列表；测试会向所选服务发送密钥和测试内容，请确认地址可信。</span></div>
    <ModalDialog v-if="adding" :title="editing ? '编辑连接' : '添加连接'" :busy="busy" @close="closeAdd">
      <p class="muted modal-intro">{{ editing ? '可修改名称、服务地址和协议。API 密钥留空则保留原值；填写新密钥将替换原值，不会回显当前完整密钥。修改密钥、地址或协议会清空已缓存的模型列表。' : '每个连接使用独立的服务地址，无需选择预设厂商。保存后不会再次显示完整密钥；首次点击「获取模型」时连接服务读取模型列表，之后会保存在本机。' }}</p>
      <form id="profile-form" class="stack-form" @submit.prevent="save">
        <label for="profile-name">连接名称 <span class="optional">最多 48 字</span></label><input id="profile-name" v-model="name" name="model-checkup-key-name" autocomplete="off" data-lpignore="true" maxlength="48" placeholder="例如：日常评测 / 备用账户" required autofocus :disabled="busy" />
        <label for="profile-base-url">Base URL <span class="optional">必填 · 模型服务地址</span></label>
        <input id="profile-base-url" v-model="baseUrl" type="url" inputmode="url" autocomplete="off" autocapitalize="none" spellcheck="false" placeholder="https://api.example.com/v1" required :disabled="busy" :aria-invalid="!!baseUrlError" :aria-describedby="`profile-url-hint profile-http-hint profile-docker-hint${baseUrlError ? ' profile-url-error' : ''}`" />
        <p id="profile-url-hint" class="field-hint">填写服务基础地址，而非具体模型调用路径；后端会统一规范化末尾的 /v1。</p>
        <p id="profile-http-hint" class="field-hint">建议使用 HTTPS。HTTP 仅限本机、私网 IP 或内部主机名，由后端校验；HTTP 会明文传输密钥和测试内容，加密存储不等于传输加密。</p>
        <p id="profile-docker-hint" class="field-hint">Docker 访问宿主机服务请使用 host.docker.internal；容器内的 localhost 指向容器自身，不是宿主机。</p>
        <p v-if="baseUrlError" id="profile-url-error" class="field-error" role="alert">{{ baseUrlError }}</p>
        <label for="profile-protocol">调用协议</label><select id="profile-protocol" v-model="protocol" :disabled="busy"><option value="chat">Chat Completions</option><option value="responses">Responses</option><option value="messages">Messages</option></select>
        <label for="profile-key">API 密钥</label><input id="profile-key" v-model="key" type="password" name="model-checkup-api-key" autocomplete="new-password" data-lpignore="true" data-1p-ignore="true" :readonly="keyLocked" @focus="keyLocked = false" spellcheck="false" maxlength="4096" :minlength="editing && !key.trim() ? undefined : 8" :placeholder="editing ? '留空保留当前密钥，或输入新的密钥' : '粘贴你的 API 密钥'" :required="!editing" :disabled="busy" />
        <p class="field-hint">提交后立即清空输入。请勿填写账号密码或本地保险箱口令。</p>
        <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      </form>
      <template #footer><button class="button" :disabled="busy" @click="closeAdd">取消</button><button form="profile-form" type="submit" class="button primary" :disabled="!canAdd || busy"><LoaderCircle v-if="busy" :size="16" class="spin" />{{ editing ? '保存修改' : '加密保存' }}</button></template>
    </ModalDialog>
    <ProbeDialog v-if="probing" :profile="probing" @close="probing = null" @probed="emit('changed')" />
    <ModalDialog v-if="removing" title="移除这个连接？" :busy="busy" @close="removing = null">
      <p>即将移除「<strong>{{ removing.name }}</strong>」。之后无法使用它发起新测试，历史报告不会删除。引用此连接的方案需重新选择连接；如有计划引用，请先归档。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <template #footer><button class="button" :disabled="busy" @click="removing = null">保留连接</button><button class="button danger" :disabled="busy" @click="remove"><LoaderCircle v-if="busy" :size="16" class="spin" />确认移除</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.connections-bar, .connection-title, .connection-actions, .security-note { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
.connections-bar { justify-content: space-between; margin-bottom: 12px; }
.connection-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 430px), 1fr)); gap: var(--content-gap, 18px); }
.connection-card { display: flex; flex-direction: column; gap: 14px; padding: var(--panel-pad, 20px); overflow-wrap: anywhere; background: linear-gradient(140deg, var(--primary-soft), var(--surface) 36%); }
.connection-card:focus-within, .connection-card:hover { border-color: color-mix(in srgb, var(--primary) 50%, var(--border)); box-shadow: var(--shadow-lift, var(--shadow-card)); }
.connection-title h2 { flex: 1 1 120px; } .connection-title .badge { white-space: normal; }
.profile-address { margin-top: -5px; }
.connection-data { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 165px), 1fr)); gap: 16px; margin-top: auto; padding-block: 14px; border-block: 1px solid var(--border); }
.connection-data > div { display: grid; align-content: start; gap: 5px; min-width: 0; }
.good { color: var(--success); }
.security-note { flex-wrap: nowrap; align-items: flex-start; margin-top: 16px; line-height: 1.65; }
.security-note svg { flex: none; margin-top: 2px; color: var(--primary-text); }
</style>

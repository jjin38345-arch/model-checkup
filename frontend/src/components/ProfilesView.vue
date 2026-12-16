<script setup lang="ts">
import { computed, onBeforeUnmount, ref } from 'vue'
import { KeyRound, Plus, PencilLine, Play, Trash2, ShieldCheck, LoaderCircle, ArrowUpRight } from 'lucide-vue-next'
import type { Profile, Protocol } from '../types'
import { api } from '../api'
import { dateTime, errorMessage, maskedCredential } from '../utils'
import ModalDialog from './ModalDialog.vue'
import ProbeDialog from './ProbeDialog.vue'
const props = defineProps<{ profiles: Profile[] }>()
const emit = defineEmits<{ changed: []; notify: [message: string]; start: [] }>()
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
function ago(at: string) {
  const seconds = Math.max(0, (Date.now() - new Date(at).getTime()) / 1000)
  if (!Number.isFinite(seconds)) return ''
  return seconds < 60 ? '刚刚' : seconds < 3600 ? `${Math.floor(seconds / 60)} 分钟前` : seconds < 86400 ? `${Math.floor(seconds / 3600)} 小时前` : `${Math.floor(seconds / 86400)} 天前`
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
async function save() {
  if (!canAdd.value || busy.value) return
  busy.value = true; error.value = ''
  const body = { name: name.value.trim(), key: key.value.trim(), protocol: protocol.value, base_url: baseUrl.value.trim() }
  key.value = ''
  try {
    const savedProfile = editing.value ? await api.updateProfile(editing.value.id, body) : await api.addProfile(body)
    const updated = !!editing.value
    adding.value = false; editing.value = null; name.value = ''; baseUrl.value = ''; emit('changed')
    emit('notify', updated ? (savedProfile.model_cache ? '密钥配置已更新，已保存的模型列表继续可用。' : '密钥配置已更新，模型列表需要重新获取。') : '密钥已加密保存，输入内容已清空。')
  }
  catch (e) { const message = errorMessage(e); error.value = body.key ? message.split(body.key).join('[密钥已隐藏]') : message }
  finally { body.key = ''; busy.value = false }
}
async function remove() {
  if (!removing.value || busy.value) return
  busy.value = true; error.value = ''
  try { await api.deleteProfile(removing.value.id); removing.value = null; emit('changed'); emit('notify', '密钥已移除，历史测试记录仍可查看。') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
onBeforeUnmount(() => { key.value = ''; baseUrl.value = '' })
</script>

<template>
  <section class="view">
    <header class="page-heading"><div><span class="eyebrow">CONNECTIONS</span><h1>密钥管理</h1><p>为每把密钥独立配置服务地址与协议，测试时按需选择。</p></div><button class="button primary" @click="openAdd"><Plus :size="17" />添加密钥</button></header>
    <div class="info-banner"><ShieldCheck :size="20" /><div><strong>密钥由本地服务加密保存</strong><p>仅手动添加 API 密钥，不收集模型服务的账号密码；列表只显示脱敏密钥。调用时会将密钥和测试内容发送至你配置的服务，请确认地址可信。</p></div></div>
    <section class="panel">
      <div class="panel-heading"><h2>已保存的密钥 <span class="count">{{ props.profiles.length }}</span></h2><span class="small muted">加密存储 · 手动管理</span></div>
      <div v-if="!profiles.length" class="empty-state"><span class="empty-icon"><KeyRound :size="28" /></span><h3>先连接一个模型服务</h3><p>填写服务的 Base URL 与 API 密钥，然后手动获取可用模型。<br />保存不会探测服务，也不会发起模型测试。</p><button class="button primary" @click="openAdd"><Plus :size="16" />添加第一把密钥</button></div>
      <div v-else class="table-wrap"><table><thead><tr><th>密钥名称 / 服务地址</th><th>已脱敏密钥</th><th>调用协议</th><th>连接状态</th><th class="align-right">操作</th></tr></thead><tbody><tr v-for="profile in profiles" :key="profile.id"><td><span class="table-name"><span class="small-icon"><KeyRound :size="16" /></span>{{ profile.name }}</span><span class="profile-base-url mono small muted">{{ profile.base_url }}</span></td><td class="mono">{{ maskedCredential(profile.masked) }}</td><td><span class="badge neutral">{{ profile.protocol }}</span></td><td><template v-if="profile.last_probe"><span class="badge" :class="profile.last_probe.ok ? 'success' : 'error'" :title="`${profile.last_probe.model}${profile.last_probe.error_kind ? ` · ${profile.last_probe.error_kind}` : ''}`">{{ profile.last_probe.ok ? `正常${profile.last_probe.total_ms ? ` · ${(profile.last_probe.total_ms / 1000).toFixed(1)}s` : ''}` : '失败' }}</span><span class="cell-sub">{{ ago(profile.last_probe.at) }} · <span class="mono">{{ profile.last_probe.model }}</span></span></template><span v-else class="small muted">未探测</span><span class="cell-sub">{{ profile.model_cache ? `模型 ${profile.model_cache.models.length} 个 · ${dateTime(profile.model_cache.fetched_at)}` : '未获取模型' }}</span></td><td class="align-right"><button class="icon-button probe-button" :aria-label="`测试连接 ${profile.name}`" title="测试连接" @click="probing = profile"><Play :size="17" /></button><button class="icon-button" :aria-label="`编辑密钥 ${profile.name}`" title="编辑" @click="openEdit(profile)"><PencilLine :size="17" /></button><button class="icon-button danger-text" :aria-label="`删除密钥 ${profile.name}`" @click="removing = profile; error = ''"><Trash2 :size="17" /></button></td></tr></tbody></table></div>
      <div v-if="profiles.length" class="panel-footer"><span class="small muted">模型列表获取后会保存在本机，之后自动显示；点击「重新获取」才会更新。</span><button class="text-button" @click="emit('start')">去开始测试<ArrowUpRight :size="15" /></button></div>
    </section>
    <ModalDialog v-if="adding" :title="editing ? '编辑 API 密钥' : '添加 API 密钥'" :busy="busy" @close="closeAdd">
      <p class="muted modal-intro">{{ editing ? '可修改名称、服务地址和协议。API 密钥留空则保留原值；填写新密钥将替换原值，不会回显当前完整密钥。修改密钥、地址或协议会清空已缓存的模型列表。' : '每把密钥使用独立的服务地址，无需选择预设厂商。保存后不会再次显示完整密钥；首次点击「获取模型」时连接服务读取模型列表，之后会保存在本机。' }}</p>
      <form id="profile-form" class="stack-form" @submit.prevent="save">
        <label for="profile-name">密钥名称 <span class="optional">最多 48 字</span></label><input id="profile-name" v-model="name" name="model-checkup-key-name" autocomplete="off" data-lpignore="true" maxlength="48" placeholder="例如：日常评测 / 备用账户" required autofocus :disabled="busy" />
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
    <ModalDialog v-if="removing" title="移除这把密钥？" :busy="busy" @close="removing = null">
      <p>即将移除「<strong>{{ removing.name }}</strong>」。之后无法使用它发起新测试，已有测试记录不会因此删除。</p><div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <template #footer><button class="button" :disabled="busy" @click="removing = null">保留密钥</button><button class="button danger" :disabled="busy" @click="remove"><LoaderCircle v-if="busy" :size="16" class="spin" />确认移除</button></template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.probe-button { color: var(--primary); }
.profile-base-url {
  display: block;
  max-width: min(28rem, 45vw);
  margin-top: 0.4rem;
  white-space: normal;
  overflow-wrap: anywhere;
}
</style>

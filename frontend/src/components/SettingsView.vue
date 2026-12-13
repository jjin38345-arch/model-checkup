<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'
import { ArrowDownToLine, Fingerprint, FolderOpen, Globe2, LoaderCircle, LockKeyhole, Power, Server, Trash2, Type, Upload } from 'lucide-vue-next'
import { api } from '../api'
import type { AppPreferences, QuestionPack, RuntimeInfo } from '../types'
import { errorMessage } from '../utils'
import ModalDialog from './ModalDialog.vue'

const emit = defineEmits<{
  settingsSaved: [preferences: AppPreferences]
  catalogChanged: []
  locked: []
  portChanged: [url: string]
  quit: []
  notify: [message: string]
}>()
const preferences = ref<AppPreferences | null>(null)
const runtime = ref<RuntimeInfo | null>(null)
const packs = ref<QuestionPack[]>([])
const loading = ref(true)
const loadError = ref('')
const fontSize = ref<AppPreferences['font_size']>(14)
const proxyMode = ref<AppPreferences['update_proxy_mode']>('system')
const proxyUrl = ref('')
const fingerprintEngine = ref<AppPreferences['fingerprint_engine']>('dubias')
const tokenizerProbe = ref(false)
const saving = ref<'font' | 'proxy' | 'fingerprint' | null>(null)
const fontError = ref('')
const fingerprintError = ref('')
const proxyError = ref('')
const fileInput = ref<HTMLInputElement>()
const importing = ref(false)
const packError = ref('')
const dialog = ref<'password' | 'port' | 'delete' | 'quit' | null>(null)
const dialogBusy = ref(false)
const dialogError = ref('')
const oldPassword = ref('')
const newPassword = ref('')
const repeatPassword = ref('')
const port = ref<number | ''>('')
const targetPack = ref<QuestionPack | null>(null)
const fontChanged = computed(() => preferences.value?.font_size !== fontSize.value)
const fingerprintChanged = computed(() => preferences.value?.fingerprint_engine !== fingerprintEngine.value || preferences.value?.tokenizer_probe !== tokenizerProbe.value)
const proxyChanged = computed(() => preferences.value?.update_proxy_mode !== proxyMode.value ||
  (proxyMode.value === 'custom' && preferences.value?.update_proxy_url !== proxyUrl.value.trim()))
const canSavePassword = computed(() => !!oldPassword.value && newPassword.value.length >= 12 && newPassword.value === repeatPassword.value)
const canSavePort = computed(() => typeof port.value === 'number' && Number.isInteger(port.value) && port.value >= 1024 && port.value <= 65535 && port.value !== runtime.value?.port)

async function load() {
  loading.value = true
  loadError.value = ''
  try {
    const [saved, current, records] = await Promise.all([api.settings(), api.runtime(), api.packs()])
    preferences.value = saved
    runtime.value = current
    packs.value = records
    fontSize.value = saved.font_size
    proxyMode.value = saved.update_proxy_mode
    proxyUrl.value = saved.update_proxy_url
    fingerprintEngine.value = saved.fingerprint_engine
    tokenizerProbe.value = saved.tokenizer_probe
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}

async function savePreference(field: 'font' | 'proxy' | 'fingerprint') {
  if (saving.value) return
  const error = field === 'font' ? fontError : field === 'fingerprint' ? fingerprintError : proxyError
  const patch: Partial<AppPreferences> = field === 'font' ? { font_size: fontSize.value }
    : field === 'fingerprint' ? { fingerprint_engine: fingerprintEngine.value, tokenizer_probe: tokenizerProbe.value }
    : { update_proxy_mode: proxyMode.value }
  if (field === 'proxy' && proxyMode.value === 'custom') patch.update_proxy_url = proxyUrl.value.trim()
  saving.value = field
  error.value = ''
  try {
    const saved = await api.saveSettings(patch)
    preferences.value = saved
    if (field === 'proxy') proxyUrl.value = saved.update_proxy_url
    emit('settingsSaved', saved)
    emit('notify', field === 'font' ? '已应用界面字号。' : field === 'fingerprint' ? '已保存指纹设置，新测试开始生效。' : '已保存指纹更新网络设置。')
  } catch (cause) {
    error.value = errorMessage(cause)
  } finally {
    saving.value = null
  }
}

function clearPasswords() {
  oldPassword.value = ''
  newPassword.value = ''
  repeatPassword.value = ''
}
function closeDialog() {
  if (dialogBusy.value) return
  clearPasswords()
  dialog.value = null
  dialogError.value = ''
  targetPack.value = null
}
function openPort() {
  port.value = runtime.value?.port ?? ''
  dialog.value = 'port'
}
function openQuit() {
  dialog.value = 'quit'
}
async function quitApp() {
  if (dialogBusy.value) return
  dialogBusy.value = true
  dialogError.value = ''
  try {
    await api.quit()
    dialog.value = null
    emit('quit')
  } catch (error) {
    dialogError.value = errorMessage(error)
  } finally {
    dialogBusy.value = false
  }
}
function removePack(pack: QuestionPack) {
  targetPack.value = pack
  dialog.value = 'delete'
}

async function changePassword() {
  if (!canSavePassword.value || dialogBusy.value) return
  dialogBusy.value = true
  dialogError.value = ''
  const body = { old_password: oldPassword.value, new_password: newPassword.value }
  clearPasswords()
  try {
    await api.changePassword(body)
    emit('locked')
    emit('notify', '口令已更改，请使用新口令解锁。')
  } catch (error) {
    dialogError.value = errorMessage(error)
  } finally {
    body.old_password = ''
    body.new_password = ''
    dialogBusy.value = false
  }
}

async function changePort() {
  const requested = port.value
  if (!canSavePort.value || typeof requested !== 'number' || dialogBusy.value) return
  dialogBusy.value = true
  dialogError.value = ''
  try {
    const response = await api.changePort({ port: requested })
    if (response.restarting && response.new_url === `http://127.0.0.1:${requested}`) emit('portChanged', response.new_url)
    else dialogError.value = '服务返回了无效地址，请查看启动窗口。'
  } catch (error) {
    dialogError.value = errorMessage(error)
  } finally {
    dialogBusy.value = false
  }
}

async function importPack(event: Event) {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file || importing.value) return
  importing.value = true
  packError.value = ''
  try {
    if (file.size > 2 * 1024 * 1024) throw new Error('题包不能超过 2 MiB。')
    const pack = await api.importPack(JSON.parse((await file.text()).replace(/^\uFEFF/, '')))
    packs.value = [...packs.value, pack]
    emit('catalogChanged')
    emit('notify', `已导入「${pack.name}」的 ${pack.cases_count} 道题。`)
  } catch (error) {
    packError.value = error instanceof SyntaxError ? '文件须为有效的 JSON。可下载示例查看格式。' : errorMessage(error)
  } finally {
    importing.value = false
  }
}

async function deletePack() {
  const pack = targetPack.value
  if (!pack || dialogBusy.value) return
  dialogBusy.value = true
  dialogError.value = ''
  try {
    await api.deletePack(pack.hash)
    packs.value = packs.value.filter(item => item.hash !== pack.hash)
    emit('catalogChanged')
    emit('notify', `已删除题包「${pack.name}」。`)
    dialog.value = null
    targetPack.value = null
  } catch (error) {
    dialogError.value = errorMessage(error)
  } finally {
    dialogBusy.value = false
  }
}

onMounted(load)
</script>

<template>
  <section class="view">
    <header class="page-heading"><div><h1>设置</h1><p>管理界面、保险箱与本机服务。</p></div></header>
    <div v-if="loading" class="panel loading-line"><LoaderCircle :size="19" class="spin" />正在读取设置…</div>
    <div v-else-if="loadError" class="alert error" role="alert"><span>{{ loadError }}</span><button class="text-button push-right" @click="load">重试</button></div>
    <div v-else-if="preferences && runtime" class="settings-grid">
      <section class="panel">
        <div class="panel-heading"><h2><Type :size="18" />界面显示</h2></div>
        <form class="section-body stack-form" @submit.prevent="savePreference('font')">
          <label for="settings-font">界面字号</label>
          <div class="input-action">
            <select id="settings-font" v-model.number="fontSize" :disabled="!!saving"><option :value="14">14 px · 默认</option><option :value="16">16 px</option><option :value="18">18 px</option><option :value="20">20 px</option></select>
            <button class="button primary" :disabled="!fontChanged || !!saving"><LoaderCircle v-if="saving === 'font'" :size="16" class="spin" />应用字号</button>
          </div>
          <p v-if="fontError" class="field-error" role="alert">{{ fontError }}</p>
        </form>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><Fingerprint :size="18" />模型指纹</h2></div>
        <form class="section-body stack-form" @submit.prevent="savePreference('fingerprint')">
          <label for="settings-fingerprint-engine">指纹引擎</label>
          <select id="settings-fingerprint-engine" v-model="fingerprintEngine" :disabled="!!saving">
            <option value="dubias">Dubias · 默认，覆盖 17 个模型家族</option>
            <option value="modeltrace">ModelTrace · 只含 GPT、Claude，库外会拒判</option>
            <option value="both">两个都跑 · 结果并排，请求和费用翻倍</option>
          </select>
          <label class="check-row"><input v-model="tokenizerProbe" type="checkbox" :disabled="!!saving" />分词器探测（另发约 12 条短请求，只作参考）</label>
          <p class="small muted">两个引擎的题目不同，不能共用同一组回答。分词器探测根据接口返回的输入 token 数判断上游分词器，并与所填模型核对；很多模型共用分词器，一致也不能证明身份。</p>
          <div class="input-action"><button class="button primary" :disabled="!fingerprintChanged || !!saving"><LoaderCircle v-if="saving === 'fingerprint'" :size="16" class="spin" />保存指纹设置</button></div>
          <p v-if="fingerprintError" class="field-error" role="alert">{{ fingerprintError }}</p>
        </form>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><LockKeyhole :size="18" />保险箱</h2></div>
        <div class="section-body settings-inline"><p class="small muted">更改口令会重新加密已保存的密钥，并要求重新解锁。</p><button class="button" @click="dialog = 'password'">更改口令</button></div>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><Globe2 :size="18" />指纹更新网络</h2></div>
        <form class="section-body stack-form" @submit.prevent="savePreference('proxy')">
          <label for="settings-proxy-mode">连接方式</label>
          <select id="settings-proxy-mode" v-model="proxyMode" :disabled="!!saving"><option value="system">跟随系统代理</option><option value="direct">直连（不经代理）</option><option value="custom">手动指定 HTTP(S) 代理</option></select>
          <template v-if="proxyMode === 'custom'">
            <label for="settings-proxy-url">代理地址</label>
            <input id="settings-proxy-url" v-model="proxyUrl" type="url" autocomplete="off" spellcheck="false" maxlength="512" :placeholder="runtime.mode === 'docker' ? 'http://host.docker.internal:7897' : 'http://127.0.0.1:7897'" :disabled="!!saving" required />
          </template>
          <p class="field-hint">仅用于从 GitHub 检查与下载指纹库。{{ runtime.mode === 'docker' ? '访问宿主机代理时使用 host.docker.internal。' : '' }}</p>
          <p v-if="proxyError" class="field-error" role="alert">{{ proxyError }}</p>
          <button class="button primary settings-save" :disabled="!proxyChanged || !!saving || (proxyMode === 'custom' && !proxyUrl.trim())"><LoaderCircle v-if="saving === 'proxy'" :size="16" class="spin" />保存联网设置</button>
        </form>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><Server :size="18" />服务端口</h2><span class="small muted">{{ runtime.mode === 'docker' ? 'Docker' : runtime.mode === 'native' ? 'Windows 免安装版' : '本地服务' }}</span></div>
        <div class="section-body stack-form">
          <div class="settings-inline"><span class="small muted">当前端口 <strong class="mono current-port">{{ runtime.port ?? '—' }}</strong></span><div class="button-row"><button v-if="runtime.can_change_port" class="button" @click="openPort">修改端口</button><button v-if="runtime.can_quit" class="button" @click="openQuit"><Power :size="16" />退出程序</button></div></div>
          <p class="field-hint">{{ runtime.port_help }}</p>
        </div>
      </section>
      <section class="panel pack-settings">
        <div class="panel-heading">
          <h2><FolderOpen :size="18" />自定义题包</h2>
          <div class="button-row"><a class="button" href="/api/packs/example" download="example-pack.json"><ArrowDownToLine :size="16" />下载示例</a><input ref="fileInput" class="visually-hidden" type="file" accept=".json,application/json" tabindex="-1" aria-label="选择 JSON 题包" @change="importPack" /><button class="button" :disabled="importing" @click="fileInput?.click()"><LoaderCircle v-if="importing" :size="16" class="spin" /><Upload v-else :size="16" />导入 JSON</button></div>
        </div>
        <div class="section-body">
          <p class="small muted">把自有题目和参考答案写成 JSON，导入后可在「其他测试」的对应分类选择。</p>
          <p v-if="packError" class="alert error" role="alert">{{ packError }}</p>
          <p v-if="!packs.length" class="field-hint">尚未导入自定义题包。</p>
          <ul v-else class="pack-list">
            <li v-for="pack in packs" :key="pack.hash"><div><strong>{{ pack.name }}</strong><span class="small muted">{{ pack.version }} · {{ pack.cases_count }} 道题</span></div><button class="text-button danger-text" :disabled="importing" :aria-label="`删除题包 ${pack.name}`" @click="removePack(pack)"><Trash2 :size="15" />删除</button></li>
          </ul>
        </div>
      </section>
    </div>
    <ModalDialog v-if="dialog" :title="dialog === 'password' ? '更改保险箱口令' : dialog === 'port' ? '修改服务端口' : dialog === 'quit' ? '退出模型检测？' : '删除自定义题包？'" :busy="dialogBusy" @close="closeDialog">
      <form v-if="dialog === 'password'" id="settings-password-form" class="stack-form" @submit.prevent="changePassword">
        <label for="old-password">当前口令</label><input id="old-password" v-model="oldPassword" type="password" autocomplete="current-password" maxlength="128" :disabled="dialogBusy" autofocus required />
        <label for="new-password">新口令</label><input id="new-password" v-model="newPassword" type="password" autocomplete="new-password" minlength="12" maxlength="128" :disabled="dialogBusy" required />
        <label for="repeat-password">确认新口令</label><input id="repeat-password" v-model="repeatPassword" type="password" autocomplete="new-password" maxlength="128" :disabled="dialogBusy" required />
        <p v-if="repeatPassword && repeatPassword !== newPassword" class="field-error">两次输入的新口令不同。</p>
        <p v-else class="field-hint">至少 12 个字符。完成后用新口令解锁。</p>
      </form>
      <form v-else-if="dialog === 'port'" id="settings-port-form" class="stack-form" @submit.prevent="changePort">
        <label for="settings-port">新端口</label><input id="settings-port" v-model.number="port" type="number" min="1024" max="65535" step="1" :disabled="dialogBusy" autofocus required />
        <p class="field-hint">选择 1024–65535 中未占用的端口。提交后本机服务会短暂重启。</p>
      </form>
      <p v-else-if="dialog === 'quit'">将停止后台运行的本机服务，页面随后不可用。数据已保存在本地，下次双击 ModelCheckup.exe 即可继续使用。</p>
      <p v-else-if="targetPack">「{{ targetPack.name }}」将从测试目录移除。已生成的历史报告仍可查看。</p>
      <p v-if="dialogError" class="alert error" role="alert">{{ dialogError }}</p>
      <template #footer>
        <button class="button" :disabled="dialogBusy" @click="closeDialog">取消</button>
        <button v-if="dialog === 'password'" form="settings-password-form" type="submit" class="button primary" :disabled="!canSavePassword || dialogBusy"><LoaderCircle v-if="dialogBusy" :size="16" class="spin" />确认更改</button>
        <button v-else-if="dialog === 'port'" form="settings-port-form" type="submit" class="button primary" :disabled="!canSavePort || dialogBusy"><LoaderCircle v-if="dialogBusy" :size="16" class="spin" />应用并重启</button>
        <button v-else-if="dialog === 'quit'" class="button danger" :disabled="dialogBusy" @click="quitApp"><LoaderCircle v-if="dialogBusy" :size="16" class="spin" />退出程序</button>
        <button v-else class="button danger" :disabled="dialogBusy" @click="deletePack"><LoaderCircle v-if="dialogBusy" :size="16" class="spin" />确认删除</button>
      </template>
    </ModalDialog>
  </section>
</template>

<style scoped>
.settings-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 18px; align-items: start; }
.settings-inline { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 12px; }
.settings-inline > p { flex: 1 1 160px; }
.settings-save { margin-top: 12px; }
.current-port { padding-left: 8px; color: var(--text); }
.pack-settings { grid-column: 1 / -1; }
.pack-settings .panel-heading { flex-wrap: wrap; }
.pack-list { padding: 0; margin: 12px 0 0; list-style: none; }
.pack-list li { display: flex; justify-content: space-between; align-items: center; gap: 12px; padding: 12px 0; border-top: 1px solid var(--border); }
.pack-list li > div { display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 12px; min-width: 0; overflow-wrap: anywhere; }
@media (max-width: 820px) { .settings-grid { grid-template-columns: minmax(0, 1fr); } }
@media (max-width: 480px) { .settings-grid .input-action { flex-wrap: wrap; } }
</style>

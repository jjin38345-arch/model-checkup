<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowDownToLine, Check, DatabaseBackup, FolderOpen, Globe2, LoaderCircle, LockKeyhole, Palette, Power, Server, Sparkles, Trash2, Type, Upload } from 'lucide-vue-next'
import { api } from '../api'
import { ACCENTS, type ThemeAccent } from '../theme'
import { MOTION_OPTIONS, type MotionPreference } from '../motion'
import type { AppPreferences, QuestionPack, RuntimeInfo } from '../types'
import { errorMessage } from '../utils'
import ModalDialog from './ModalDialog.vue'
import PasswordRules from './PasswordRules.vue'

const props = defineProps<{ accent: ThemeAccent; motion?: MotionPreference }>()
const emit = defineEmits<{
  accentChanged: [accent: ThemeAccent]
  motionChanged: [motion: MotionPreference]
  settingsSaved: [preferences: AppPreferences]
  catalogChanged: []
  locked: []
  portChanged: [url: string]
  quit: []
  notify: [message: string]
}>()
const groups = [
  { id: 'appearance', name: '外观', icon: Palette }, { id: 'tests', name: '测试', icon: FolderOpen },
  { id: 'data', name: '数据与备份', icon: DatabaseBackup }, { id: 'environment', name: '运行环境', icon: Server },
]
function jump(id: string) {
  const title = document.getElementById(id)
  title?.focus({ preventScroll: true })
  title?.scrollIntoView({ block: 'start' })
}
const preferences = ref<AppPreferences | null>(null)
const runtime = ref<RuntimeInfo | null>(null)
const packs = ref<QuestionPack[]>([])
const loading = ref(true)
const loadError = ref('')
const fontSize = ref<AppPreferences['font_size']>(16)
const proxyMode = ref<AppPreferences['update_proxy_mode']>('system')
const proxyUrl = ref('')
const saving = ref<'font' | 'proxy' | null>(null)
const fontError = ref('')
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
const motionValue = computed(() => props.motion ?? 'system')
function changeMotion(value: MotionPreference) { emit('motionChanged', value) }
const fontChanged = computed(() => preferences.value?.font_size !== fontSize.value)
const proxyChanged = computed(() => preferences.value?.update_proxy_mode !== proxyMode.value ||
  (proxyMode.value === 'custom' && preferences.value?.update_proxy_url !== proxyUrl.value.trim()))
const canSavePassword = computed(() => !!oldPassword.value && newPassword.value.length >= 12 && /[A-Za-z]/.test(newPassword.value) && /[0-9]/.test(newPassword.value) && newPassword.value === repeatPassword.value)
const canSavePort = computed(() => typeof port.value === 'number' && Number.isInteger(port.value) && port.value >= 1024 && port.value <= 65535 && port.value !== runtime.value?.port)
const dataBusy = ref<'backup' | 'open' | null>(null)
const dataError = ref('')
const lifetime = new AbortController()
async function downloadBackup() {
  if (dataBusy.value) return
  dataBusy.value = 'backup'; dataError.value = ''
  try {
    const response = await fetch(api.backupUrl(), { signal: lifetime.signal, credentials: 'same-origin', cache: 'no-store' })
    if (response.status === 401) { emit('locked'); return }
    if (!response.ok) {
      const body = await response.json().catch(() => null)
      throw new Error(body?.detail || `备份导出失败（HTTP ${response.status}）`)
    }
    const disposition = response.headers.get('content-disposition') || ''
    const filename = /filename="?([^";]+)"?/.exec(disposition)?.[1] || 'modelcheckup-backup.zip'
    const archive = await response.blob()
    if (lifetime.signal.aborted) return
    const url = URL.createObjectURL(archive)
    const link = document.createElement('a'); link.href = url; link.download = filename; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    emit('notify', '一致性备份已导出，请按包含明文报告的私人数据妥善保管。')
  } catch (error) { dataError.value = errorMessage(error) }
  finally { dataBusy.value = null }
}
async function openDataDirectory() {
  if (dataBusy.value) return
  dataBusy.value = 'open'; dataError.value = ''
  try { await api.openDataDir(); emit('notify', '已请求系统打开数据目录。') }
  catch (error) { dataError.value = errorMessage(error) }
  finally { dataBusy.value = null }
}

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
  } catch (error) {
    loadError.value = errorMessage(error)
  } finally {
    loading.value = false
  }
}

async function savePreference(field: 'font' | 'proxy') {
  if (saving.value) return
  const error = field === 'font' ? fontError : proxyError
  const patch: Partial<AppPreferences> = field === 'font' ? { font_size: fontSize.value } : { update_proxy_mode: proxyMode.value }
  if (field === 'proxy' && proxyMode.value === 'custom') patch.update_proxy_url = proxyUrl.value.trim()
  saving.value = field
  error.value = ''
  try {
    const saved = await api.saveSettings(patch)
    preferences.value = saved
    if (field === 'proxy') proxyUrl.value = saved.update_proxy_url
    emit('settingsSaved', saved)
    emit('notify', field === 'font' ? '已应用界面字号。' : '已保存指纹更新网络设置。')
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
onBeforeUnmount(() => { lifetime.abort(); clearPasswords(); proxyUrl.value = '' })
</script>

<template>
  <section class="view">
    <header class="page-heading"><div><span class="eyebrow">PREFERENCES</span><h1>设置</h1><p>管理这台设备的外观、测试资源和本地数据。</p></div><span v-if="runtime" class="badge neutral">{{ runtime.mode === 'docker' ? 'Docker' : runtime.mode === 'native' ? 'Windows 免安装版' : '本地服务' }}</span></header>
    <div v-if="loading" class="panel loading-line"><LoaderCircle :size="19" class="spin" />正在读取设置…</div>
    <div v-else-if="loadError" class="alert error" role="alert"><span>{{ loadError }}</span><button class="text-button push-right" @click="load">重试</button></div>
    <div v-else-if="preferences && runtime" class="settings-grid">
      <nav class="settings-jump" aria-label="设置分类">
        <button v-for="group in groups" :key="group.id" class="button small-button" @click="jump(group.id)"><component :is="group.icon" :size="15" />{{ group.name }}</button>
      </nav>
      <h2 id="appearance" class="settings-label" tabindex="-1">外观</h2>
      <section class="panel theme-settings">
        <div class="panel-heading"><div><h2><Palette :size="18" />配色主题</h2><p>点选立即生效，选择保存在这台浏览器。</p></div><span class="badge accent-current">{{ ACCENTS.find(option => option.id === props.accent)?.name }}</span></div>
        <fieldset class="accent-options" aria-label="选择配色主题">
          <legend class="visually-hidden">配色主题</legend>
          <label v-for="option in ACCENTS" :key="option.id" class="accent-option" :class="{ selected: props.accent === option.id }">
            <input class="visually-hidden" type="radio" name="settings-accent" :value="option.id" :checked="props.accent === option.id" @change="emit('accentChanged', option.id)" />
            <span class="accent-preview" :style="{ '--preview-bg': option.preview.background, '--preview-surface': option.preview.surface, '--preview-accent': option.preview.accent, '--preview-strong': option.preview.strong, '--preview-muted': option.preview.muted }" aria-hidden="true"><span class="accent-preview-card"><i /><i /><i /></span><span class="accent-preview-button" /></span>
            <span class="accent-copy"><strong>{{ option.name }}</strong><span>{{ option.description }}</span></span>
            <Check v-if="props.accent === option.id" class="accent-check" :size="15" aria-hidden="true" />
          </label>
        </fieldset>
        <p class="field-hint accent-hint">右上角的月亮 / 太阳按钮可随时切换浅色与深色，每套配色都有对应的明暗外观。</p>
      </section>
      <section class="panel display-settings">
        <div class="panel-heading"><h2><Type :size="18" />界面显示</h2></div>
        <form class="section-body stack-form" @submit.prevent="savePreference('font')">
          <label for="settings-font">界面字号</label>
          <div class="input-action">
            <select id="settings-font" v-model.number="fontSize" :disabled="!!saving"><option :value="14">14 px</option><option :value="16">16 px · 默认</option><option :value="18">18 px</option><option :value="20">20 px</option></select>
            <button class="button primary" :disabled="!fontChanged || !!saving"><LoaderCircle v-if="saving === 'font'" :size="16" class="spin" />应用字号</button>
          </div>
          <p v-if="fontError" class="field-error" role="alert">{{ fontError }}</p>
          <div class="motion-setting">
            <span class="motion-label" id="motion-setting-label"><Sparkles :size="14" />动态特效</span>
            <div class="motion-options" role="radiogroup" aria-labelledby="motion-setting-label">
              <label v-for="option in MOTION_OPTIONS" :key="option.value" class="motion-option" :class="{ selected: motionValue === option.value }">
                <input type="radio" name="settings-motion" :value="option.value" :checked="motionValue === option.value" @change="changeMotion(option.value)" />
                <span class="motion-option-copy"><strong>{{ option.label }}</strong><small>{{ option.description }}</small></span>
                <Check v-if="motionValue === option.value" :size="14" class="motion-check" aria-hidden="true" />
              </label>
            </div>
            <p class="field-hint">只影响这台浏览器里的显示效果，不影响测试和后台运行。</p>
          </div>
        </form>
      </section>
      <h2 id="tests" class="settings-label" tabindex="-1">测试</h2>
      <section class="panel pack-settings">
        <div class="panel-heading">
          <h2><FolderOpen :size="18" />自定义题包</h2>
          <div class="button-row"><a class="button" href="/api/packs/example" download="example-pack.json"><ArrowDownToLine :size="16" />下载示例</a><input ref="fileInput" class="visually-hidden" type="file" accept=".json,application/json" tabindex="-1" aria-label="选择 JSON 题包" @change="importPack" /><button class="button" :disabled="importing" @click="fileInput?.click()"><LoaderCircle v-if="importing" :size="16" class="spin" /><Upload v-else :size="16" />导入 JSON</button></div>
        </div>
        <div class="section-body">
          <p class="small muted">把自有题目和参考答案写成 JSON，导入后可在「其他测试」中选择。改变题库不会改写已有回答。</p>
          <p v-if="packError" class="alert error" role="alert">{{ packError }}</p>
          <p v-if="!packs.length" class="field-hint">尚未导入自定义题包。</p>
          <ul v-else class="pack-list">
            <li v-for="pack in packs" :key="pack.hash"><div><strong>{{ pack.name }}</strong><span class="small muted">{{ pack.version }} · {{ pack.cases_count }} 道题</span></div><button class="text-button danger-text" :disabled="importing" :aria-label="`删除题包 ${pack.name}`" @click="removePack(pack)"><Trash2 :size="15" />删除</button></li>
          </ul>
        </div>
      </section>
      <h2 id="data" class="settings-label" tabindex="-1">数据与备份</h2>
      <section class="panel data-settings">
        <div class="panel-heading"><h2><DatabaseBackup :size="18" />本地备份</h2><span class="small muted">{{ runtime.mode === 'docker' ? 'Docker 命名卷' : '本机目录' }}</span></div>
        <div class="section-body stack-form">
          <p class="small muted data-path">数据位置：<span class="mono">{{ runtime.data_dir }}</span></p>
          <p class="field-hint">备份包含加密保存的 API 密钥配置和<strong>明文测试报告</strong>，不含当前会话、Cookie 或日志。请按私人数据妥善保管；恢复需按文档停服操作，不提供一键覆盖恢复。</p>
          <p v-if="runtime.mode === 'docker'" class="field-hint">Docker 数据由命名卷管理，网页不能直接打开宿主机目录；请下载备份，或按文档使用受控卷流程。</p>
          <div class="button-row"><button class="button primary" :disabled="!!dataBusy" @click="downloadBackup"><LoaderCircle v-if="dataBusy === 'backup'" :size="16" class="spin" /><DatabaseBackup v-else :size="16" />{{ dataBusy === 'backup' ? '正在生成…' : '导出一致性备份' }}</button><button v-if="runtime.mode === 'native' && runtime.can_open_data_dir" class="button" :disabled="!!dataBusy" @click="openDataDirectory"><FolderOpen :size="16" />{{ dataBusy === 'open' ? '正在打开…' : '打开数据目录' }}</button></div>
          <p v-if="dataError" class="alert error" role="alert">{{ dataError }}</p>
        </div>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><LockKeyhole :size="18" />保险箱</h2></div>
        <div class="section-body settings-inline"><p class="small muted">更改口令会重新加密已保存的密钥，并要求重新解锁。</p><button class="button" @click="dialog = 'password'">更改口令</button></div>
      </section>
      <h2 id="environment" class="settings-label" tabindex="-1">运行环境</h2>
      <section class="panel">
        <div class="panel-heading"><h2><Server :size="18" />服务端口</h2><span class="small muted">{{ runtime.mode === 'docker' ? 'Docker' : runtime.mode === 'native' ? 'Windows 免安装版' : '本地服务' }}</span></div>
        <div class="section-body stack-form">
          <div class="settings-inline"><span class="small muted">当前端口 <strong class="mono current-port">{{ runtime.port ?? '—' }}</strong></span><div class="button-row"><button v-if="runtime.mode === 'native' && runtime.can_change_port" class="button" @click="openPort">修改端口</button><button v-if="runtime.mode === 'native' && runtime.can_quit" class="button" @click="openQuit"><Power :size="16" />退出程序</button></div></div>
          <p class="field-hint">{{ runtime.port_help }}</p>
          <p v-if="runtime.mode === 'docker'" class="field-hint">端口映射和启停由 Docker 管理，页面不能退出容器或更改映射。</p>
          <p v-else-if="runtime.mode === 'native'" class="field-hint">Windows 免安装版可在这里管理本机服务。退出前请先结束任务、导出备份。</p>
        </div>
      </section>
      <section class="panel">
        <div class="panel-heading"><h2><Globe2 :size="18" />指纹更新网络</h2></div>
        <form class="section-body stack-form" @submit.prevent="savePreference('proxy')">
          <label for="settings-proxy-mode">连接方式</label>
          <select id="settings-proxy-mode" v-model="proxyMode" :disabled="!!saving"><option value="system">跟随系统代理</option><option value="direct">直连（不经代理）</option><option value="custom">手动指定 HTTP(S) 代理</option></select>
          <template v-if="proxyMode === 'custom'">
            <label for="settings-proxy-url">代理地址</label>
            <input id="settings-proxy-url" v-model="proxyUrl" type="url" autocomplete="off" spellcheck="false" maxlength="512" :placeholder="runtime.mode === 'docker' ? 'http://host.docker.internal:7890' : 'http://127.0.0.1:7890'" :disabled="!!saving" required />
          </template>
          <p class="field-hint">仅用于检查和下载指纹数据，不改变模型请求的网络设置。{{ runtime.mode === 'docker' ? '访问宿主机代理时使用 host.docker.internal。' : '' }}</p>
          <p v-if="proxyError" class="field-error" role="alert">{{ proxyError }}</p>
          <button class="button primary settings-save" :disabled="!proxyChanged || !!saving || (proxyMode === 'custom' && !proxyUrl.trim())"><LoaderCircle v-if="saving === 'proxy'" :size="16" class="spin" />保存联网设置</button>
        </form>
      </section>
    </div>
    <ModalDialog v-if="dialog" :title="dialog === 'password' ? '更改保险箱口令' : dialog === 'port' ? '修改服务端口' : dialog === 'quit' ? '退出模型检测？' : '删除自定义题包？'" :busy="dialogBusy" @close="closeDialog">
      <form v-if="dialog === 'password'" id="settings-password-form" class="stack-form" @submit.prevent="changePassword">
        <label for="old-password">当前口令</label><input id="old-password" v-model="oldPassword" type="password" autocomplete="current-password" maxlength="128" :disabled="dialogBusy" autofocus required />
        <label for="new-password">新口令</label><input id="new-password" v-model="newPassword" type="password" autocomplete="new-password" minlength="12" maxlength="128" placeholder="至少 12 位，包含字母和数字" :disabled="dialogBusy" required /><PasswordRules :value="newPassword" />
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
.settings-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: var(--content-gap, 18px); align-items: start; overflow-wrap: anywhere; }
.theme-settings, .display-settings, .settings-label, .settings-jump { grid-column: 1 / -1; }
.settings-jump { display: flex; gap: 8px; flex-wrap: wrap; }
.settings-label { scroll-margin-top: 82px; display: flex; gap: 10px; align-items: center; padding-top: 6px; }
.settings-label::after { content: ""; flex: 1; height: 1px; background: linear-gradient(90deg, var(--border), transparent); }
.settings-grid .panel-heading { flex-wrap: wrap; gap: 9px; }
.settings-grid .input-action { flex-wrap: wrap; }
.settings-grid .button-row { flex-wrap: wrap; }
.display-settings .input-action { max-width: 390px; }
.data-path { overflow-wrap: anywhere; }
.motion-setting { margin-top: 18px; padding-top: 16px; border-top: 1px solid var(--border); }
.motion-label { display: flex; align-items: center; gap: 6px; margin-bottom: 9px; color: var(--text); font-size: calc(13px * var(--font-scale, 1)); font-weight: 500; }
.motion-options { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 185px), 1fr)); gap: 9px; }
.motion-option { position: relative; display: flex; align-items: flex-start; gap: 9px; margin: 0 !important; padding: 10px 12px; border: 1px solid var(--border); border-radius: 12px; background: var(--surface); cursor: pointer; font-weight: 400 !important; transition: background-color .2s, border-color .2s, box-shadow .2s; }
.motion-option:hover { border-color: color-mix(in srgb, var(--primary) 32%, var(--border)); background: var(--surface-subtle); }
.motion-option.selected { border-color: color-mix(in srgb, var(--primary) 55%, var(--border)); background: linear-gradient(135deg, var(--surface), var(--primary-soft)); box-shadow: 0 4px 12px color-mix(in srgb, var(--primary) 8%, transparent); }
.motion-option input { width: 15px !important; height: 15px !important; min-height: 0 !important; flex: none; margin: 3px 0 0 !important; padding: 0; border: 0; background: none; accent-color: var(--primary); }
.motion-option-copy { display: flex; flex: 1; min-width: 0; flex-direction: column; gap: 2px; }
.motion-option-copy strong { color: var(--text); font-size: calc(12px * var(--font-scale, 1)); font-weight: 600; }
.motion-option-copy small { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); line-height: 1.45; }
.motion-check { flex: none; margin-top: 2px; color: var(--primary-text); }
.motion-option:has(input:focus-visible) { outline: 3px solid var(--focus); outline-offset: 2px; }
.motion-option input:focus-visible { outline: none; }
.theme-settings .panel-heading > div { display: block; }
.theme-settings .panel-heading p { margin-top: 3px; }
.accent-current { margin-left: auto; color: var(--primary-text); background: var(--primary-soft); }
.accent-options { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 12px; padding: 20px; margin: 0; border: 0; min-width: 0; }
.accent-option { position: relative; display: flex; flex-direction: column; align-items: stretch; gap: 10px; min-width: 0; padding: 10px; border: 1px solid var(--border); border-radius: 16px; background: var(--surface); cursor: pointer; transition: transform .18s, border-color .18s, box-shadow .18s, background .18s; }
.accent-option:hover { transform: translateY(-3px); border-color: color-mix(in srgb, var(--primary) 42%, var(--border)); box-shadow: 0 8px 18px color-mix(in srgb, var(--text) 8%, transparent); }
.accent-option:active { transform: translateY(-1px) scale(.985); }
.accent-option.selected { border-color: var(--primary); background: color-mix(in srgb, var(--primary-soft) 50%, var(--surface)); box-shadow: 0 0 0 2px color-mix(in srgb, var(--primary) 18%, transparent); }
.accent-option:has(input:focus-visible) { outline: 3px solid var(--focus); outline-offset: 3px; }
.accent-option input:focus-visible { outline: none; }
.accent-preview { display: flex; align-items: center; gap: 8px; padding: 12px 10px; border-radius: 11px; background: var(--preview-bg); }
.accent-preview-card { display: flex; flex: 1; flex-direction: column; gap: 5px; padding: 9px; border-radius: 8px; background: var(--preview-surface); box-shadow: 0 2px 6px color-mix(in srgb, var(--text) 8%, transparent); }
.accent-preview-card i { display: block; height: 4px; border-radius: 99px; background: var(--preview-muted); opacity: .7; }
.accent-preview-card i:first-child { width: 64%; height: 6px; opacity: 1; background: var(--preview-strong); }
.accent-preview-card i:last-child { width: 78%; }
.accent-preview-button { display: block; flex: 0 0 19px; width: 19px; height: 19px; border-radius: 7px; background: var(--preview-accent); box-shadow: 0 2px 5px color-mix(in srgb, var(--preview-accent) 28%, transparent); }
.accent-copy { display: flex; flex-direction: column; gap: 2px; min-width: 0; padding-inline: 2px; }
.accent-copy strong { font-size: calc(13px * var(--font-scale, 1)); }
.accent-copy > span { color: var(--muted); font-size: calc(11px * var(--font-scale, 1)); line-height: 1.55; }
.accent-check { position: absolute; top: -6px; right: -6px; padding: 4px; box-sizing: content-box; border: 2px solid var(--surface); border-radius: 50%; color: var(--on-primary); background: var(--primary); }
.accent-hint { padding: 0 20px 18px; margin-top: 0; }
@media (max-width: 980px) { .accent-options { grid-template-columns: repeat(3, minmax(0, 1fr)); } }
@media (max-width: 560px) { .accent-options { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 9px; padding: 14px; } .accent-hint { padding-inline: 14px; } }
@media (max-width: 340px) { .accent-options { grid-template-columns: minmax(0, 1fr); } }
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

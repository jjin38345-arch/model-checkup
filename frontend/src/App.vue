<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import {
  Activity, ArrowUpRight, CalendarClock, ChevronRight, CircleAlert, Fingerprint, FlaskConical, History,
  Info, KeyRound, LayoutDashboard, LoaderCircle, LockKeyhole, Moon, RefreshCw, Settings, ShieldCheck, Sun, X,
} from 'lucide-vue-next'
import type { AppPreferences, AppStatus, Catalog, Profile, RetestDraft } from './types'
import { api, ApiError, clearSession } from './api'
import { clearHistoryState } from './useHistory'
import { readServiceStatus, useService } from './useService'
import { errorMessage } from './utils'
import { THEME_STORAGE_KEY, applyThemeAttributes, readAccent, resolveThemeMode, saveAccent, type ThemeAccent, type ThemeMode } from './theme'
import { applyMotionAttribute, readMotion, saveMotion, type MotionPreference } from './motion'
import AuthGate from './components/AuthGate.vue'
import RunBuilder from './components/RunBuilder.vue'
import ProfilesView from './components/ProfilesView.vue'
import HistoryView from './components/HistoryView.vue'
import RunResults from './components/RunResults.vue'
import FingerprintsView from './components/FingerprintsView.vue'
import ModalDialog from './components/ModalDialog.vue'
import SettingsView from './components/SettingsView.vue'
import SchedulesView from './components/SchedulesView.vue'
import DashboardView from './components/DashboardView.vue'

const nav = [
  { id: 'overview', name: '概览', compact: '概览', icon: LayoutDashboard },
  { id: 'start', name: '开始测试', compact: '新建', icon: FlaskConical },
  { id: 'history', name: '测试记录', compact: '记录', icon: History },
  { id: 'profiles', name: '连接管理', compact: '连接', icon: KeyRound },
  { id: 'fingerprints', name: '指纹库', compact: '指纹库', icon: Fingerprint },
  { id: 'schedules', name: '定时测试', compact: '定时', icon: CalendarClock },
  { id: 'settings', name: '设置', compact: '设置', icon: Settings },
] as const
type Page = typeof nav[number]['id']
const page = ref<Page>('overview')
const runId = ref('')
const scheduleSourceRunId = ref('')
const status = ref<AppStatus | null>(null)
const booting = ref(true)
const bootError = ref('')
const restartUrl = ref('')
const quitDone = ref(false)
const builderLoaded = ref(false)
const retestDraft = shallowRef<RetestDraft | null>(null)
const addOnOpen = ref(false)
const profilesError = ref('')
const workspaceError = ref('')
const profiles = ref<Profile[]>([])
const catalog = ref<Catalog | null>(null)
const workspaceLoading = ref(false)
const locking = ref(false)
const lockOpen = ref(false)
const lockError = ref('')
const toast = ref('')
const theme = ref<ThemeMode>('light')
const accent = ref<ThemeAccent>('warm')
const motion = ref<MotionPreference>('system')
let toastTimer: ReturnType<typeof setTimeout> | undefined
let workspaceGeneration = 0
let profileGeneration = 0
const activeIndex = computed(() => nav.findIndex(item => item.id === page.value))
const pageName = computed(() => nav[activeIndex.value].name)
const navStyle = computed(() => ({
  '--nav-i': activeIndex.value, '--nav-col': activeIndex.value % 4, '--nav-row': Math.floor(activeIndex.value / 4),
}))
const themeLabel = computed(() => theme.value === 'light' ? '切换到深色主题' : '切换到浅色主题')
const { service, start: startService, stop: stopService, check: checkService } = useService(current => {
  if (!current.unlocked) onExpired()
  // 同一会话保持对象身份；锁定响应到达时可判断原会话是否已经失效。
  if (status.value) Object.assign(status.value, current)
})
const serviceLabel = computed(() => service.error ? '本地服务不可用' : service.lastSeen ? '本地服务已连接' : '正在检查本地服务')
const serviceTime = computed(() => service.lastSeen ? new Date(service.lastSeen).toLocaleTimeString('zh-CN', { hour12: false }) : '')

function applyTheme() {
  applyThemeAttributes(document.documentElement, document.querySelector('meta[name="theme-color"]'), theme.value, accent.value)
}
function toggleTheme() {
  theme.value = theme.value === 'light' ? 'dark' : 'light'; applyTheme()
  try { localStorage.setItem(THEME_STORAGE_KEY, theme.value) } catch { /* Private browsing may disallow storage. */ }
}
function changeAccent(value: ThemeAccent) {
  accent.value = value; applyTheme()
  try { saveAccent(localStorage, value) } catch { /* The current session keeps the selected theme. */ }
}
function changeMotion(value: MotionPreference) {
  motion.value = value
  applyMotionAttribute(document.documentElement, value)
  try { saveMotion(localStorage, value) } catch { /* The current session keeps the selected motion. */ }
}

function readRoute() {
  const hash = window.location.hash.slice(1)
  runId.value = ''
  if (hash.startsWith('/runs/')) {
    page.value = 'history'
    try { runId.value = decodeURIComponent(hash.slice(6)) } catch { /* 无效链接退回记录页。 */ }
  } else {
    page.value = nav.find(item => `/${item.id}` === hash)?.id || 'overview'
  }
  if (page.value === 'start') builderLoaded.value = true
  else retestDraft.value = null
  if (page.value !== 'profiles') addOnOpen.value = false
  if (page.value !== 'schedules') scheduleSourceRunId.value = ''
}
// 新路由渲染后再回到页首，保留列表离开时的位置，不让吸顶栏遮住标题。
async function focusRouteMain() {
  await nextTick()
  const main = document.getElementById('main-content')
  main?.focus({ preventScroll: true })
  window.scrollTo({ top: 0 })
}
// 「跳转到主内容」快捷链接：聚焦主内容即可，不能把页面滚回最顶部。
async function focusMain() {
  await nextTick()
  document.getElementById('main-content')?.focus()
}
function routeChanged() { readRoute(); void focusRouteMain() }
function navigate(target: Page) {
  scheduleSourceRunId.value = ''
  retestDraft.value = null
  addOnOpen.value = false
  const hash = `#/${target}`
  if (window.location.hash === hash) routeChanged()
  else window.location.hash = hash
}
function scheduleFromRun(id: string) { navigate('schedules'); scheduleSourceRunId.value = id }
function retest(draft: RetestDraft) { navigate('start'); retestDraft.value = draft }
function addConnection() { navigate('profiles'); addOnOpen.value = true }
function openRun(id: string) {
  const hash = `#/runs/${encodeURIComponent(id)}`
  if (window.location.hash === hash) routeChanged()
  else window.location.hash = hash
}
function notify(message: string) {
  toast.value = message
  clearTimeout(toastTimer)
  toastTimer = setTimeout(() => { toast.value = '' }, 5500)
}
async function loadProfiles() {
  const own = ++profileGeneration
  try {
    const data = await api.profiles()
    if (own !== profileGeneration || !status.value?.unlocked) return
    profiles.value = data
    profilesError.value = ''
  } catch (e) {
    if (own === profileGeneration) profilesError.value = errorMessage(e)
  }
}
function applyFontSize(size: number) {
  if (![14, 16, 18, 20].includes(size)) return
  document.documentElement.style.setProperty('--font-scale', String(size / 14))
  try { localStorage.setItem('model-checkup-font-size', String(size)) } catch { /* Presentation preference is optional. */ }
}
function settingsSaved(preferences: AppPreferences) { applyFontSize(preferences.font_size) }
async function loadWorkspace() {
  const own = ++workspaceGeneration
  workspaceLoading.value = true
  workspaceError.value = ''
  const [, questions, preferences] = await Promise.allSettled([loadProfiles(), api.catalog(), api.settings()])
  if (own !== workspaceGeneration || !status.value?.unlocked) return
  if (questions.status === 'fulfilled') catalog.value = questions.value
  if (preferences.status === 'fulfilled') settingsSaved(preferences.value)
  const errors = [questions, preferences].flatMap(result => result.status === 'rejected' ? [errorMessage(result.reason)] : [])
  workspaceError.value = [...new Set(errors)].join(' ')
  workspaceLoading.value = false
}
async function refreshOverview() {
  await checkService()
  if (status.value?.unlocked && !service.error && !workspaceLoading.value) await loadWorkspace()
}
async function boot() {
  booting.value = true
  bootError.value = ''
  try {
    const current = await readServiceStatus()
    if (current.unlocked) {
      try { await api.session() } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e
        current.unlocked = false
      }
    }
    status.value = current
    if (current.unlocked) { startService(); await loadWorkspace() }
    else clearSession()
  } catch (e) { bootError.value = errorMessage(e) }
  finally { booting.value = false }
}
function unlocked() {
  status.value = { configured: true, unlocked: true, version: status.value?.version || '' }
  startService()
  void loadWorkspace()
  void focusRouteMain()
}
function expire() {
  workspaceGeneration++
  profileGeneration++
  stopService()
  clearSession()
  clearHistoryState()
  if (status.value) status.value.unlocked = false
  retestDraft.value = null
  scheduleSourceRunId.value = ''
  builderLoaded.value = addOnOpen.value = lockOpen.value = workspaceLoading.value = false
  profiles.value = []
  catalog.value = null
  workspaceError.value = profilesError.value = toast.value = ''
  lockError.value = ''
  clearTimeout(toastTimer)
  runId.value = ''
  page.value = 'overview'
  window.history.replaceState(null, '', '#/overview')
}
function onExpired() {
  if (!status.value?.unlocked) return
  expire()
  notify('会话已失效，请重新解锁本地保险箱。')
}
function onPortChanged(url: string) { restartUrl.value = url; expire() }
function onQuit() { quitDone.value = true; expire() }
async function lock() {
  if (locking.value) return
  locking.value = true
  lockError.value = ''
  const session = status.value
  try {
    await api.lock()
    if (!session?.unlocked) return
    expire()
    notify('保险箱已锁定。')
  } catch (e) {
    if (session?.unlocked) lockError.value = errorMessage(e)
  } finally { locking.value = false }
}

onMounted(() => {
  try { theme.value = resolveThemeMode(localStorage.getItem(THEME_STORAGE_KEY), window.matchMedia('(prefers-color-scheme: dark)').matches) } catch { /* Theme preference is optional. */ }
  try { accent.value = readAccent(localStorage) } catch { /* Accent preference is optional. */ }
  try { motion.value = readMotion(localStorage) } catch { motion.value = 'system' }
  applyMotionAttribute(document.documentElement, motion.value)
  try { applyFontSize(Number(localStorage.getItem('model-checkup-font-size')) || 16) } catch { applyFontSize(16) }
  applyTheme()
  readRoute()
  window.addEventListener('hashchange', routeChanged)
  window.addEventListener('vault-session-expired', onExpired)
  void boot()
})
onBeforeUnmount(() => {
  clearTimeout(toastTimer)
  window.removeEventListener('hashchange', routeChanged)
  window.removeEventListener('vault-session-expired', onExpired)
})
</script>

<template>
  <a href="#main-content" class="skip-link" @click.prevent="focusMain">跳转到主内容</a>
  <div v-if="!status?.unlocked || booting" class="locked-workspace">
    <header class="welcome-topbar">
      <div class="brand">
        <span class="brand-mark"><Activity :size="24" :stroke-width="2.4" /></span>
        <span><strong>模型检测</strong><small>Model Checkup</small></span>
      </div>
      <button class="icon-button" :aria-label="themeLabel" :title="themeLabel" @click="toggleTheme">
        <Moon v-if="theme === 'light'" :size="20" /><Sun v-else :size="20" />
      </button>
    </header>
    <main v-if="booting" id="main-content" tabindex="-1" class="boot-state">
      <LoaderCircle :size="30" class="spin" /><h1 role="status">正在检查本地服务…</h1>
    </main>
    <main v-else-if="bootError" id="main-content" tabindex="-1" class="boot-state">
      <span class="empty-icon"><CircleAlert :size="28" /></span><h1>暂时无法打开工作台</h1>
      <p class="muted" role="alert">{{ bootError }}</p>
      <button class="button primary" @click="boot"><RefreshCw :size="16" />重新连接</button>
      <p class="small muted">请确认程序仍在运行，且当前地址与服务端口一致。</p>
    </main>
    <main v-else-if="quitDone" id="main-content" tabindex="-1" class="boot-state">
      <h1>模型检测已退出</h1><p class="muted">可以关闭这个标签页。下次使用时双击 ModelCheckup.exe。</p>
    </main>
    <main v-else-if="restartUrl" id="main-content" tabindex="-1" class="boot-state">
      <h1>本机服务正在切换端口</h1><p class="muted">新端口就绪后会自动打开新页面；也可以点下面的按钮，在新地址重新解锁。</p><a class="button primary" :href="restartUrl">打开新地址 <ArrowUpRight :size="16" /></a>
    </main>
    <AuthGate v-else-if="status" id="main-content" tabindex="-1" :configured="status.configured" @unlocked="unlocked" />
    <footer class="welcome-footer">
      <span><ShieldCheck :size="15" />密钥在本机加密保存</span>
      <span v-if="status?.version">v{{ status.version }}</span>
    </footer>
  </div>
  <div v-else class="app-shell">
    <aside class="sidebar">
      <a href="#/overview" class="brand" aria-label="模型检测概览">
        <span class="brand-mark"><Activity :size="24" :stroke-width="2.4" /></span>
        <span class="brand-name"><strong>模型检测</strong><small>Model Checkup</small></span>
      </a>
      <div class="nav-label">工作空间</div>
      <nav class="nav-tabs" aria-label="主导航" :style="navStyle">
        <a v-for="item in nav" :key="item.id" :href="'#/' + item.id" class="nav-item"
          :aria-label="item.name" :class="{ active: page === item.id }" :aria-current="page === item.id ? 'page' : undefined"
          @click.exact.prevent="navigate(item.id)">
          <component :is="item.icon" :size="20" aria-hidden="true" />
          <span class="nav-full">{{ item.name }}</span><span class="nav-short">{{ item.compact }}</span>
        </a>
      </nav>
      <div class="sidebar-bottom">
        <button class="local-service" :disabled="service.checking" :aria-busy="service.checking"
          :aria-label="serviceLabel + '，重新检查'" :title="serviceLabel + '，重新检查'" @click="checkService()">
          <span class="status-dot" :class="service.error ? 'status-dot-error' : 'status-dot-live'" aria-hidden="true" />
          <span class="service-name">{{ serviceLabel }}</span><RefreshCw :size="14" :class="{ spin: service.checking }" />
          <small v-if="serviceTime">最近响应 {{ serviceTime }}</small>
        </button>
      </div>
    </aside>
    <div class="workspace">
      <header class="topbar">
        <div class="breadcrumb">
          <span>工作空间</span><ChevronRight :size="14" />
          <template v-if="runId"><a href="#/history">测试记录</a><ChevronRight :size="14" /></template>
          <strong>{{ runId ? '测试报告' : pageName }}</strong>
        </div>
        <div class="topbar-actions">
          <span class="unlock-status"><ShieldCheck :size="16" />保险箱已解锁</span>
          <button class="button small-button lock-button" aria-label="锁定保险箱" :disabled="locking" @click="lockOpen = true">
            <LockKeyhole :size="15" />锁定
          </button>
          <span class="topbar-divider" />
          <button class="icon-button" :aria-label="themeLabel" :title="themeLabel" @click="toggleTheme">
            <Moon v-if="theme === 'light'" :size="19" /><Sun v-else :size="19" />
          </button>
        </div>
      </header>
      <main id="main-content" tabindex="-1" class="main-content">
        <div v-if="service.error" class="alert error workspace-alert" role="alert">
          <CircleAlert :size="18" /><span>{{ service.error }} 当前内容可能不是最新状态。</span>
          <button class="text-button push-right" :disabled="service.checking" @click="checkService()">重新连接</button>
        </div>
        <div v-if="workspaceError || profilesError" class="alert error workspace-alert" role="alert">
          <CircleAlert :size="18" /><span>{{ profilesError }} {{ workspaceError }}</span>
          <button class="text-button push-right" :disabled="workspaceLoading" @click="loadWorkspace">重新加载</button>
        </div>
        <DashboardView v-if="page === 'overview'" :profiles="profiles" :catalog="catalog" :version="status.version"
          :service="service" :workspace-loading="workspaceLoading" :profiles-unavailable="!!profilesError"
          @refresh="refreshOverview" @start="navigate('start')" @profiles="navigate('profiles')" @add="addConnection"
          @fingerprints="navigate('fingerprints')" @schedules="navigate('schedules')" @history="navigate('history')" @open-run="openRun" />
        <RunBuilder v-if="builderLoaded" v-show="page === 'start'" :active="page === 'start'"
          :profiles="profiles" :catalog="catalog" :loading="workspaceLoading" :retest-draft="page === 'start' ? retestDraft : null"
          @draft-consumed="retestDraft = null" @manage-keys="navigate('profiles')" @started="openRun" @retry="loadWorkspace"
          @catalog-changed="loadWorkspace" @models-changed="loadProfiles" @notify="notify" />
        <HistoryView v-if="page === 'history' && !runId" :catalog="catalog" @open="openRun" @start="navigate('start')" />
        <RunResults v-if="page === 'history' && runId" :id="runId" :key="runId" :catalog="catalog" :profiles="profiles"
          @back="navigate('history')" @notify="notify" @schedule="scheduleFromRun" @started="openRun" @open-run="openRun" @retest="retest" />
        <ProfilesView v-if="page === 'profiles'" :profiles="profiles" :add-on-open="addOnOpen" @add-consumed="addOnOpen = false"
          @changed="loadProfiles" @notify="notify" @start="navigate('start')" />
        <FingerprintsView v-if="page === 'fingerprints'" @notify="notify" @open-settings="navigate('settings')" />
        <SchedulesView v-if="page === 'schedules'" :profiles="profiles" :source-run-id="scheduleSourceRunId"
          @open-run="openRun" @notify="notify" @source-consumed="scheduleSourceRunId = ''" />
        <SettingsView v-if="page === 'settings'" :accent="accent" :motion="motion" @accent-changed="changeAccent"
          @motion-changed="changeMotion" @locked="expire" @settings-saved="settingsSaved" @catalog-changed="loadWorkspace"
          @port-changed="onPortChanged" @quit="onQuit" @notify="notify" />
      </main>
      <footer class="workspace-footer"><span>模型检测 · v{{ status.version }}</span><span>按项目看结果，不合成 IQ 分数</span></footer>
    </div>
  </div>
  <div v-if="toast" class="toast" role="status">
    <Info :size="18" /><span>{{ toast }}</span><button class="icon-button" aria-label="关闭提示" @click="toast = ''"><X :size="16" /></button>
  </div>
  <ModalDialog v-if="lockOpen" title="锁定本地保险箱？" :busy="locking" @close="lockOpen = false; lockError = ''">
    <p>页面会清除当前连接、结果和未提交的表单，已保存的记录仍在本机。</p>
    <p class="muted">锁定会取消当前会话中排队和运行的测试，但已发送的请求仍可能计费。重新进入需要输入独立口令。</p>
    <p v-if="lockError" class="alert error" role="alert">未能确认保险箱已锁定。{{ lockError }}</p>
    <template #footer>
      <button class="button" :disabled="locking" @click="lockOpen = false; lockError = ''">返回工作台</button>
      <button class="button primary" :disabled="locking" @click="lock">
        <LoaderCircle v-if="locking" class="spin" :size="16" /><LockKeyhole v-else :size="16" />确认锁定
      </button>
    </template>
  </ModalDialog>
</template>

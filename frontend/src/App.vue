<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue'
import { Activity, ArrowUpRight, CalendarClock, Check, ChevronRight, CircleAlert, Fingerprint, FlaskConical, History, KeyRound, LayoutDashboard, LoaderCircle, LockKeyhole, Moon, Settings, ShieldCheck, Sun, X } from 'lucide-vue-next'
import type { AppPreferences, AppStatus, Catalog, Profile } from './types'
import { api, clearSession } from './api'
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
type Page = 'overview' | 'start' | 'history' | 'profiles' | 'fingerprints' | 'schedules' | 'settings'
const nav = [{ id: 'overview' as const, name: '概览', icon: LayoutDashboard },
  { id: 'start' as const, name: '开始测试', icon: FlaskConical },
  { id: 'history' as const, name: '测试记录', icon: History },
  { id: 'profiles' as const, name: '密钥管理', icon: KeyRound },
  { id: 'fingerprints' as const, name: '指纹库', icon: Fingerprint },
  { id: 'schedules' as const, name: '定时测试', icon: CalendarClock },
  { id: 'settings' as const, name: '设置', icon: Settings },
]
const page = ref<Page>('overview')
const runId = ref('')
const scheduleSourceRunId = ref('')
const status = ref<AppStatus | null>(null)
const booting = ref(true)
const bootError = ref('')
const restartUrl = ref('')
const workspaceError = ref('')
const profiles = ref<Profile[]>([])
const catalog = ref<Catalog | null>(null)
const workspaceLoading = ref(false)
const locking = ref(false)
const lockOpen = ref(false)
const toast = ref('')
const theme = ref<ThemeMode>('light')
const accent = ref<ThemeAccent>('warm')
const motion = ref<MotionPreference>('system')
let toastTimer: ReturnType<typeof setTimeout> | undefined
let workspaceGeneration = 0
const pageName = computed(() => nav.find(item => item.id === page.value)?.name || '概览')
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
  if (hash.startsWith('/runs/')) { page.value = 'history'; try { runId.value = decodeURIComponent(hash.slice(6)) } catch { runId.value = '' }; return }
  const match = nav.find(item => `/${item.id}` === hash)
  page.value = match?.id || 'overview'; runId.value = ''
}
// 路由切换：只把焦点移到主内容并回到页首，不调用 scrollIntoView（主区域紧贴滚动容器顶部，会被吸顶的 60px 顶栏遮住页面标题）。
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
function routeChanged() { readRoute(); window.scrollTo({ top: 0 }); void focusRouteMain() }
function navigate(target: Page) {
  scheduleSourceRunId.value = ''
  const hash = `#/${target}`
  if (window.location.hash === hash) routeChanged()
  else window.location.hash = hash
}
// 先导航再写入来源报告：同一个报告再次点“设为定时测试”也会重新触发弹窗，
// 而普通地进入定时页（侧栏、返回等）不会残留上一次报告的预填。
function scheduleFromRun(id: string) { navigate('schedules'); scheduleSourceRunId.value = id }
function openRun(id: string) {
  const hash = `#/runs/${encodeURIComponent(id)}`
  if (window.location.hash === hash) routeChanged()
  else window.location.hash = hash
}
function notify(message: string) { toast.value = message; clearTimeout(toastTimer); toastTimer = setTimeout(() => { toast.value = '' }, 5500) }
async function loadProfiles() {
  const own = workspaceGeneration
  try { const data = await api.profiles(); if (own === workspaceGeneration && status.value?.unlocked) profiles.value = data }
  catch (e) { if (own === workspaceGeneration) workspaceError.value = errorMessage(e) }
}
function applyFontSize(size: number) {
  if (![14, 16, 18, 20].includes(size)) return
  document.documentElement.style.setProperty('--font-scale', String(size / 14))
  try { localStorage.setItem('model-checkup-font-size', String(size)) } catch { /* Presentation preference is optional. */ }
}
function settingsSaved(preferences: AppPreferences) { applyFontSize(preferences.font_size) }
async function loadWorkspace() {
  const own = ++workspaceGeneration
  workspaceLoading.value = true; workspaceError.value = ''
  const [profileResult, catalogResult, settingsResult] = await Promise.allSettled([api.profiles(), api.catalog(), api.settings()])
  if (own !== workspaceGeneration || !status.value?.unlocked) return
  if (profileResult.status === 'fulfilled') profiles.value = profileResult.value
  if (catalogResult.status === 'fulfilled') catalog.value = catalogResult.value
  if (settingsResult.status === 'fulfilled') settingsSaved(settingsResult.value)
  const errors = [profileResult, catalogResult].filter(result => result.status === 'rejected').map(result => errorMessage((result as PromiseRejectedResult).reason))
  workspaceError.value = [...new Set(errors)].join(' ')
  workspaceLoading.value = false
}
async function boot() {
  booting.value = true; bootError.value = ''
  try {
    status.value = await api.status()
    if (status.value.unlocked) {
      try { await api.session() } catch { status.value.unlocked = false; clearSession() }
    } else { clearSession() }
    if (status.value.unlocked) await loadWorkspace()
  } catch (e) { bootError.value = errorMessage(e) }
  finally { booting.value = false }
}
async function unlocked() { status.value = { configured: true, unlocked: true, version: status.value?.version || '' }; await loadWorkspace(); notify('工作台已解锁。测试仅在你确认后开始。') }
function expire() {
  workspaceGeneration++; clearSession(); if (status.value) status.value.unlocked = false
  profiles.value = []; catalog.value = null; workspaceError.value = ''; lockOpen.value = false
}
function onExpired() { expire(); notify('会话已失效，请重新解锁本地保险箱。') }
function onPortChanged(url: string) { restartUrl.value = url; expire() }
const quitDone = ref(false)
function onQuit() { quitDone.value = true; expire() }
async function lock() {
  locking.value = true; workspaceError.value = ''
  try { await api.lock(); expire(); notify('保险箱已锁定。') }
  catch (e) { workspaceError.value = errorMessage(e); lockOpen.value = false }
  finally { locking.value = false }
}
onMounted(() => {
  try { theme.value = resolveThemeMode(localStorage.getItem(THEME_STORAGE_KEY), window.matchMedia('(prefers-color-scheme: dark)').matches) } catch { /* Theme preference is optional. */ }
  try { accent.value = readAccent(localStorage) } catch { /* Accent preference is optional. */ }
  try { motion.value = readMotion(localStorage) } catch { motion.value = 'system' }
  applyMotionAttribute(document.documentElement, motion.value)
  try { applyFontSize(Number(localStorage.getItem('model-checkup-font-size')) || 16) } catch { applyFontSize(16) }
  applyTheme(); readRoute(); window.addEventListener('hashchange', routeChanged); window.addEventListener('vault-session-expired', onExpired); void boot()
})
onBeforeUnmount(() => { clearTimeout(toastTimer); window.removeEventListener('hashchange', routeChanged); window.removeEventListener('vault-session-expired', onExpired) })
</script>

<template>
  <a href="#main-content" class="skip-link" @click.prevent="focusMain">跳转到主内容</a>
  <div v-if="!status?.unlocked || booting" class="locked-workspace">
    <header class="welcome-topbar"><div class="brand"><span class="brand-mark"><Activity :size="23" :stroke-width="2.3" /></span><span><strong>模型检测</strong><small>Model Checkup</small></span></div><div class="button-row"><span class="local-label"><span class="status-dot" />仅本地保存</span><button class="icon-button theme-button" :aria-label="theme === 'light' ? '切换到深色主题' : '切换到浅色主题'" @click="toggleTheme"><Moon v-if="theme === 'light'" :size="19" /><Sun v-else :size="19" /></button></div></header>
    <div v-if="booting" id="main-content" tabindex="-1" class="boot-state"><LoaderCircle :size="29" class="spin" /><h1>正在连接本地工作台</h1><p class="muted">检查伴随服务与保险箱状态…</p></div>
    <div v-else-if="bootError" id="main-content" tabindex="-1" class="boot-state"><span class="empty-icon"><CircleAlert :size="28" /></span><h1>本地服务暂不可用</h1><p class="muted">{{ bootError }}</p><button class="button primary" @click="boot">重新连接</button><p class="small muted">确认应用仍在运行，并使用它显示的本地地址。</p></div>
    <main v-else-if="quitDone" id="main-content" tabindex="-1" class="boot-state">
      <h1>模型检测已退出</h1><p class="muted">可以关闭这个标签页。下次使用时双击 ModelCheckup.exe。</p>
    </main>
    <main v-else-if="restartUrl" id="main-content" tabindex="-1" class="boot-state">
      <h1>本机服务正在切换端口</h1><p class="muted">新端口就绪后会自动打开新页面；也可以点下面的按钮，在新地址重新解锁。</p><a class="button primary" :href="restartUrl">打开新地址 <ArrowUpRight :size="16" /></a>
    </main>
    <AuthGate v-else-if="status" id="main-content" tabindex="-1" :configured="status.configured" @unlocked="unlocked" />
    <footer class="welcome-footer"><span>本地优先，审慎判断。</span><span>API 调用按服务商规则计费 <span class="dot-separator">·</span> {{ status?.version ? `v${status.version}` : '模型检测' }}</span></footer>
  </div>
  <div v-else class="app-shell">
    <aside class="sidebar"><a href="#/overview" class="brand" aria-label="模型检测概览"><span class="brand-mark"><Activity :size="23" :stroke-width="2.3" /></span><span><strong>模型检测</strong><small>Model Checkup</small></span></a><div class="nav-label">工作空间</div><nav aria-label="主导航"><a v-for="item in nav" :key="item.id" :href="`#/${item.id}`" class="nav-item" :class="{ active: page === item.id }" :aria-current="page === item.id ? 'page' : undefined" @click.prevent="navigate(item.id)"><component :is="item.icon" :size="19" /><span>{{ item.name }}</span><ChevronRight v-if="page === item.id" :size="14" class="nav-chevron" /></a></nav><div class="sidebar-bottom"><div class="local-service"><span class="status-dot status-dot-live" aria-hidden="true" /><strong>本地服务已连接</strong><span class="small muted">v{{ status.version }}</span></div><p>密钥在本地加密保存<br />每次测试都由你确认开始</p><button class="sidebar-help" @click="navigate('profiles')"><ShieldCheck :size="15" />管理你的连接<ArrowUpRight :size="14" /></button></div></aside>
    <div class="workspace"><header class="topbar"><div class="breadcrumb"><span>工作空间</span><ChevronRight :size="14" /><strong>{{ pageName }}</strong><template v-if="runId"><ChevronRight :size="14" /><span>检测结果</span></template></div><div class="topbar-actions"><span class="unlock-status"><span class="status-dot" />保险箱已解锁</span><button class="button small-button lock-button" :disabled="locking" @click="lockOpen = true"><LockKeyhole :size="14" />锁定</button><span class="topbar-divider" /><button class="icon-button" :aria-label="theme === 'light' ? '切换到深色主题' : '切换到浅色主题'" @click="toggleTheme"><Moon v-if="theme === 'light'" :size="18" /><Sun v-else :size="18" /></button></div></header>
       <main id="main-content" tabindex="-1" class="main-content"><div v-if="workspaceError" class="alert error workspace-alert" role="alert"><CircleAlert :size="17" /><span>{{ workspaceError }}</span><button class="text-button push-right" @click="loadWorkspace">重新加载</button></div><DashboardView v-if="page === 'overview'" :profiles="profiles" :catalog="catalog" :version="status.version" @start="navigate('start')" @profiles="navigate('profiles')" @fingerprints="navigate('fingerprints')" @schedules="navigate('schedules')" @open-run="openRun" /><RunBuilder v-show="page === 'start'" :profiles="profiles" :catalog="catalog" :loading="workspaceLoading" @manage-keys="navigate('profiles')" @started="openRun" @retry="loadWorkspace" @catalog-changed="loadWorkspace" @models-changed="loadProfiles" @notify="notify" /><HistoryView v-if="page === 'history' && !runId" @open="openRun" @start="navigate('start')" /><RunResults v-if="page === 'history' && runId" :id="runId" :key="runId" :catalog="catalog" :profiles="profiles" @back="navigate('history')" @notify="notify" @schedule="scheduleFromRun" @started="openRun" @open-run="openRun" /><ProfilesView v-if="page === 'profiles'" :profiles="profiles" @changed="loadProfiles" @notify="notify" @start="navigate('start')" /><FingerprintsView v-if="page === 'fingerprints'" @notify="notify" @open-settings="navigate('settings')" /><SchedulesView v-if="page === 'schedules'" :profiles="profiles" :source-run-id="scheduleSourceRunId" @open-run="openRun" @notify="notify" @source-consumed="scheduleSourceRunId = ''" /><SettingsView v-if="page === 'settings'" :accent="accent" :motion="motion" @accent-changed="changeAccent" @motion-changed="changeMotion" @locked="expire" @settings-saved="settingsSaved" @catalog-changed="loadWorkspace" @port-changed="onPortChanged" @quit="onQuit" @notify="notify" /></main>
      <footer class="workspace-footer"><span>模型检测 <span class="dot-separator">/</span> 看能力，也看证据</span><span><ShieldCheck :size="12" />本地优先 · 非 IQ 诊断</span></footer>
    </div>
  </div>
  <div v-if="toast" class="toast" role="status"><Check :size="18" /><span>{{ toast }}</span><button class="icon-button" aria-label="关闭提示" @click="toast = ''"><X :size="15" /></button></div>
  <ModalDialog v-if="lockOpen" title="锁定本地保险箱？" :busy="locking" @close="lockOpen = false"><p>锁定后需要重新输入独立口令。当前页面中的密钥信息与结果会被清除，服务端记录仍保留。</p><p class="muted">锁定会取消当前会话的排队和运行任务，但不能保证上游立即停止计费。</p><template #footer><button class="button" :disabled="locking" @click="lockOpen = false">返回工作台</button><button class="button primary" :disabled="locking" @click="lock"><LoaderCircle v-if="locking" class="spin" :size="16" /><LockKeyhole v-else :size="16" />确认锁定</button></template></ModalDialog>
</template>
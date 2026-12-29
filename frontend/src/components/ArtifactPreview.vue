<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { LoaderCircle, Maximize2, RefreshCw } from 'lucide-vue-next'
import type { TestResult } from '../types'
import { displayStatus, safeArtifactUrl } from '../utils'

const props = defineProps<{ runId: string; result: TestResult }>()
const artifact = computed(() => {
  if (props.result.detail_loaded === false || !['passed', 'failed', 'review'].includes(displayStatus(props.result))
    || props.result.module !== 'svg' || typeof window === 'undefined') return
  const url = safeArtifactUrl(props.result.artifact_url, window.location.origin)
  const base = `/api/runs/${encodeURIComponent(props.runId)}/results/${encodeURIComponent(props.result.id)}/artifact`
  const path = url?.split('?')[0]
  if (path === `${base}.html` || path === `${base}.svg`) return url
})
const html = computed(() => artifact.value?.split('?')[0].endsWith('.html'))
const frame = ref<HTMLIFrameElement>()
const picture = ref<HTMLImageElement>()
const height = ref(480)
const version = ref(0)
const loading = ref(true)
const error = ref('')
const fullscreenError = ref('')
let timeout: ReturnType<typeof setTimeout> | undefined
let diagnostic: AbortController | undefined
let observer: ResizeObserver | undefined
let width = 0
let grows = 0

function reset() {
  version.value++
  clearTimeout(timeout)
  diagnostic?.abort()
  diagnostic = undefined
  observer?.disconnect()
  observer = undefined
  width = grows = 0
}
function fitFrame() {
  const nextWidth = frame.value?.clientWidth ?? 0
  if (!nextWidth || nextWidth === width) return
  width = nextWidth
  height.value = Math.round(Math.min(Math.max(width * 0.625, 360), 720))
  grows = 0
}
function ready() {
  clearTimeout(timeout)
  diagnostic?.abort()
  diagnostic = undefined
  loading.value = false
}
function onFrameMessage(event: MessageEvent) {
  if (!frame.value?.contentWindow || event.source !== frame.value.contentWindow || event.origin !== 'null') return
  const content: unknown = event.data?.modelcheckupHeight
  const viewport: unknown = event.data?.modelcheckupViewport
  if (typeof content !== 'number' || typeof viewport !== 'number' || !Number.isFinite(content)
    || !Number.isFinite(viewport) || viewport <= 0 || content <= 0) return
  ready()
  // 只读取隔离页面的尺寸回执。页面使用 100vh 时不应无限增高。
  if (content <= viewport + 2 || grows >= 3) return
  grows++
  height.value = Math.min(Math.max(Math.ceil(content) + 4, height.value), 1200)
}

// iframe 的 load 也会在 401/404 时触发。只有缺少尺寸回执或图像失败时才单独诊断，正常预览不重复下载。
async function diagnose() {
  const path = artifact.value
  if (!path || !loading.value || diagnostic) return
  const request = diagnostic = new AbortController()
  let message = html.value ? '预览未收到页面响应，请重新加载或核对原始回答。' : '作品图像未能显示，请重新加载。'
  try {
    const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store', redirect: 'error',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(5000)]) })
    void response.body?.cancel().catch(() => {})
    if (request.signal.aborted) return
    if (response.status === 401) {
      message = '会话已过期，重新解锁后再查看作品。'
      window.dispatchEvent(new Event('vault-session-expired'))
    } else if (response.status === 404) message = '作品未保存或记录已被替换，请刷新报告。'
    else if (!response.ok) message = `读取作品失败（HTTP ${response.status}）。`
  } catch { message = '读取作品超时或服务不可用，请检查本地服务。' }
  if (request.signal.aborted) return
  error.value = message
  ready()
  observer?.disconnect()
}
async function load(renew = false) {
  if (renew) reset()
  error.value = fullscreenError.value = ''
  loading.value = !!artifact.value
  if (!artifact.value) return
  const own = version.value
  timeout = setTimeout(() => { void diagnose() }, 8000)
  await nextTick()
  if (version.value !== own || !frame.value) return
  fitFrame()
  if (typeof ResizeObserver !== 'undefined') {
    observer = new ResizeObserver(fitFrame)
    observer.observe(frame.value)
  }
}
async function fullscreen() {
  fullscreenError.value = ''
  const element = frame.value || picture.value
  const own = version.value
  if (!element?.requestFullscreen) {
    fullscreenError.value = '当前浏览器不支持全屏，请在下方预览。'
    return
  }
  try { await element.requestFullscreen() }
  catch { if (own === version.value) fullscreenError.value = '无法进入全屏，请检查浏览器权限。' }
}
onMounted(() => { window.addEventListener('message', onFrameMessage); void load() })
watch(artifact, () => { void load(true) })
onBeforeUnmount(() => { reset(); window.removeEventListener('message', onFrameMessage) })
</script>

<template>
  <section class="artifact-preview" aria-label="作品预览">
    <header>
      <h3>作品预览<template v-if="artifact"> · {{ html ? 'HTML 动画' : 'SVG 图像' }}</template></h3>
      <div v-if="artifact" class="button-row">
        <button type="button" class="text-button" @click="load(true)"><RefreshCw :size="15" />重新加载</button>
        <button type="button" class="button small-button" :disabled="loading || !!error" @click="fullscreen"><Maximize2 :size="15" />全屏</button>
      </div>
    </header>
    <p v-if="!artifact" class="alert warning" role="alert">没有可用的完整作品，或地址未通过同源检查。</p>
    <template v-else>
      <p v-if="loading" class="inline-icon muted" role="status"><LoaderCircle class="spin" :size="16" />正在加载隔离预览…</p>
      <p v-if="error" class="alert warning" role="alert">{{ error }}</p>
      <iframe v-else-if="html" :key="version" ref="frame" :src="artifact" sandbox="allow-scripts" referrerpolicy="no-referrer"
        title="模型生成的 HTML 动画（禁网沙箱）" :style="{ height: `${height}px` }" @load="fitFrame" @error="diagnose" />
      <img v-else :key="`image-${version}`" ref="picture" :src="artifact" alt="模型生成的 SVG 作品，作为静态图像显示" @load="ready" @error="diagnose" />
      <p v-if="fullscreenError" class="alert warning" role="alert">{{ fullscreenError }}</p>
      <template v-if="html">
        <p v-if="result.watermark_code" class="watermark-line">校验码 <strong class="mono">{{ result.watermark_code }}</strong> ·
          <span v-if="result.watermark_text_found === true">静态文字中已找到</span>
          <span v-else-if="result.watermark_text_found === false">静态文字中未找到</span>
          <span v-else>未核验静态文字</span>。请人工核对画面右下角的校验码与动画效果。</p>
        <p class="muted">禁网沙箱内播放，可拖动右下角调整高度。HTML 动画不调用模型裁判，只能人工评审。</p>
      </template>
      <p v-else class="muted">仅以图像显示，不执行 SVG 脚本。</p>
    </template>
  </section>
</template>

<style scoped>
.artifact-preview { margin: 6px 0 20px; overflow-wrap: anywhere; }
header { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 16px; margin-bottom: 10px; }
header h3 { margin: 0; font-size: calc(14px * var(--font-scale)); }
.artifact-preview p { font-size: calc(12px * var(--font-scale)); }
.watermark-line { margin-top: 12px; }
.watermark-line strong { color: var(--primary-text); letter-spacing: .08em; }
.artifact-preview img, iframe { display: block; width: 100%; border: 1px solid var(--border); border-radius: var(--radius-sm, 10px); background: #fff; }
.artifact-preview img { object-fit: contain; max-height: min(75vh, 900px); }
iframe { resize: vertical; max-height: 1200px; }
.artifact-preview :fullscreen { width: 100%; height: 100% !important; max-height: none; border: 0; border-radius: 0; resize: none; }
</style>

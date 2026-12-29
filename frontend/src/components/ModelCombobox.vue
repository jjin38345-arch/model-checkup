<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { Check, ChevronDown } from 'lucide-vue-next'
import { COMBO_MIN_HEIGHT, placeCombobox, type ComboLayout } from '../modelComboboxLayout'

// 候选列表是独立的顶层浮层，不参与弹窗内容区排版，不依赖 dialog 的 overflow 或 sticky 页脚。
const props = withDefaults(defineProps<{
  modelValue: string
  options: readonly string[]
  listId?: string
  disabled?: boolean
  allowTyping?: boolean
  minWidth?: number
  placeholder?: string
}>(), { listId: 'model-combobox-list', disabled: false, allowTyping: true, minWidth: 0, placeholder: '从列表选择，或直接输入模型名' })
const emit = defineEmits<{ 'update:modelValue': [value: string] }>()

const root = ref<HTMLElement>()
const list = ref<HTMLElement>()
const teleportTarget = ref<HTMLElement | null>(null)
const open = ref(false)
const typed = ref(false)
const query = ref('')
const activeIndex = ref(-1)
const layout = ref<ComboLayout>(placeCombobox({ left: 0, width: 0, top: 0, bottom: 0 }, window.innerWidth, window.innerHeight))
let dialogAnchor: HTMLDialogElement | null = null
let resizeObserver: ResizeObserver | null = null

// open 始终表示候选实际可见。筛选为空、空间不足、禁用或卸载都会关闭，避免留下'看不见但仍打开'的状态。
const shown = computed(() => {
  const keyword = typed.value ? query.value.trim().toLowerCase() : ''
  return keyword ? props.options.filter(item => item.toLowerCase().includes(keyword)) : props.options
})
const listVisible = computed(() => open.value && shown.value.length > 0)
const listStyle = computed(() => {
  const { left, width, maxHeight, top, bottom } = layout.value
  // 定位值经自定义属性交给样式表的顶层浮层规则；不要在顶层 UA 默认样式上另写内联定位。
  return {
    '--combo-left': `${left}px`,
    '--combo-width': `${width}px`,
    '--combo-top': top === null ? 'auto' : `${top}px`,
    '--combo-bottom': bottom === null ? 'auto' : `${bottom}px`,
    '--combo-max-height': `${maxHeight}px`,
  }
})
function optionId(index: number) { return `${props.listId}-${index}` }
function focusInput() { root.value?.querySelector<HTMLInputElement>('input')?.focus() }
function scrollActiveIntoView() {
  if (!listVisible.value || activeIndex.value < 0 || !list.value) return
  const item = list.value.querySelector<HTMLElement>(`[data-index='${activeIndex.value}']`)
  if (item && typeof item.scrollIntoView === 'function') item.scrollIntoView({ block: 'nearest' })
}
function syncActive() {
  const current = shown.value.findIndex(item => item === props.modelValue)
  activeIndex.value = current >= 0 ? current : (shown.value.length ? 0 : -1)
  void nextTick(scrollActiveIntoView)
}
function updateRect() {
  if (!root.value || !listVisible.value) return
  const box = root.value.getBoundingClientRect()
  if (box.bottom <= 0 || box.top >= window.innerHeight) { hide(); return }
  // 上下均受视口约束；最高度不足正常显示一项（含内边距/边框）时直接收起，不留空壳。
  const next = placeCombobox({ left: box.left, width: box.width, top: box.top, bottom: box.bottom }, window.innerWidth, window.innerHeight, props.minWidth)
  layout.value = next
  if (next.maxHeight < COMBO_MIN_HEIGHT) hide()
}
function show(keepTyping = false) {
  if (props.disabled) return
  if (!keepTyping) { typed.value = false; query.value = '' }
  // 没有候选时保持关闭，不留下看不见的打开态；之后模型列表到达也不会自行弹出。
  if (!shown.value.length) { hide(); activeIndex.value = -1; return }
  if (!open.value) open.value = true
  updateRect()
  if (listVisible.value) syncActive()
  else activeIndex.value = -1
}
function hide(focusInputAfter = false) {
  if (!open.value) return
  open.value = false
  activeIndex.value = -1
  if (focusInputAfter) focusInput()
}
function toggle() {
  if (listVisible.value) { hide(true); return }
  show()
  // @mousedown.prevent 保留原焦点；若此前焦点不在输入框，展开后把键盘输入交给模型字段。
  focusInput()
}
function openFromInput() { if (!listVisible.value) show() }
function onInput(event: Event) {
  typed.value = true
  query.value = (event.target as HTMLInputElement).value
  emit('update:modelValue', query.value)
  // 输入无匹配时列表隐藏；之后再输入出现匹配会自动重新展开。不使用旧的隐藏打开状态。
  if (!shown.value.length) { activeIndex.value = -1; hide(); return }
  if (!open.value) open.value = true
  updateRect()
  if (listVisible.value) syncActive()
}
function pick(item: string) { emit('update:modelValue', item); typed.value = false; query.value = ''; hide(true) }
// 鼠标悬停仅由指针实际移动触发（pointermove），不用 mouseenter：
// 键盘滚动列表时某一行可能恰好滑到静止的鼠标下方，mouseenter 会抢占键盘选中的位置。
function onKeydown(event: KeyboardEvent) {
  if (event.isComposing || event.keyCode === 229) return
  const count = shown.value.length
  if (event.key === 'Escape') { if (listVisible.value) { event.preventDefault(); hide(true) } return }
  if (event.key === 'Tab' && listVisible.value) { hide(); return }
  if (event.key === 'ArrowDown') { event.preventDefault(); if (!listVisible.value) { show(); return } if (count) { activeIndex.value = (activeIndex.value + 1) % count; void nextTick(scrollActiveIntoView) } return }
  if (event.key === 'ArrowUp') { event.preventDefault(); if (!listVisible.value) { show(); return } if (count) { activeIndex.value = activeIndex.value <= 0 ? count - 1 : activeIndex.value - 1; void nextTick(scrollActiveIntoView) } return }
  if (event.key === 'Home' && listVisible.value && count) { event.preventDefault(); activeIndex.value = 0; void nextTick(scrollActiveIntoView); return }
  if (event.key === 'End' && listVisible.value && count) { event.preventDefault(); activeIndex.value = count - 1; void nextTick(scrollActiveIntoView); return }
  if (event.key === 'Enter' && listVisible.value && activeIndex.value >= 0 && activeIndex.value < count) { event.preventDefault(); pick(shown.value[activeIndex.value]) }
}
// 原生 dialog.showModal() 位于浏览器顶层。普通 fixed 元素无论 z-index 多高都在它下面；
// 而且对话框外的元素会被判为 inert，无法交互。因此列表在挂载时挂到所属 dialog 内，
// 再用原生 Popover（manual）进入顶层，避开 dialog 滚动裁剪的同时仍可被指针命中。
// manual 关闭浏览器自带的外部点击/闪烁逻辑，交互由本组件统一管理，不误关外层弹窗。
watch(listVisible, async visible => {
  await nextTick()
  const element = list.value as (HTMLElement & { showPopover?: () => void; hidePopover?: () => void }) | undefined
  if (!element) return
  try {
    if (visible && !element.matches(':popover-open')) element.showPopover?.()
    else if (!visible && element.matches(':popover-open')) element.hidePopover?.()
  } catch { /* 没有原生 Popover 时退化为同一套固定定位与滚动样式。 */ }
}, { flush: 'post' })
function isInside(node: EventTarget | null) {
  const target = node as Node | null
  return !!target && (!!root.value?.contains(target) || !!list.value?.contains(target))
}
function onPointerDown(event: Event) { if (listVisible.value && !isInside(event.target)) hide() }
// 列表自身的滚动只滚候选项；只有弹窗或页面滚动时才重新定位于输入框。
function onScroll(event: Event) { if (listVisible.value && !list.value?.contains(event.target as Node)) updateRect() }
function onViewportChange() { if (listVisible.value) updateRect() }
// 弹窗本身尺寸可能异步变化（校验提示、启用提醒），或父级过渡动画结束时移动位置；观察锚点而不是只靠 window.resize。
function onAnchorActivity(event: Event) { if (event.target === dialogAnchor) onViewportChange() }
function onDocumentKeydown(event: KeyboardEvent) { if (!event.isComposing && event.keyCode !== 229 && event.key === 'Escape' && listVisible.value) { event.preventDefault(); hide(true) } }
watch(() => props.disabled, value => { if (value) hide() })
watch(() => props.options.slice(), () => {
  if (!open.value) return
  if (!shown.value.length) hide()
  else syncActive()
})
onMounted(() => {
  dialogAnchor = root.value?.closest('dialog') || null
  teleportTarget.value = dialogAnchor || document.body
  if (typeof ResizeObserver !== 'undefined' && root.value) {
    resizeObserver = new ResizeObserver(onViewportChange)
    resizeObserver.observe(root.value)
    if (dialogAnchor) resizeObserver.observe(dialogAnchor)
  }
  dialogAnchor?.addEventListener('animationend', onAnchorActivity)
  dialogAnchor?.addEventListener('transitionend', onAnchorActivity)
  window.addEventListener('resize', onViewportChange)
  window.addEventListener('scroll', onScroll, true)
  document.addEventListener('pointerdown', onPointerDown, true)
  document.addEventListener('keydown', onDocumentKeydown, true)
})
onBeforeUnmount(() => {
  resizeObserver?.disconnect(); resizeObserver = null
  dialogAnchor?.removeEventListener('animationend', onAnchorActivity)
  dialogAnchor?.removeEventListener('transitionend', onAnchorActivity)
  window.removeEventListener('resize', onViewportChange)
  window.removeEventListener('scroll', onScroll, true)
  document.removeEventListener('pointerdown', onPointerDown, true)
  document.removeEventListener('keydown', onDocumentKeydown, true)
  const element = list.value as (HTMLElement & { hidePopover?: () => void }) | undefined
  try { if (element?.matches(':popover-open')) element.hidePopover?.() } catch { /* 卸载即自动离开顶层。 */ }
})
</script>

<template>
  <div ref='root' class='model-combobox' :class='{ open: listVisible }'>
    <input :id='listId' :value='modelValue' class='mono' autocomplete='off' spellcheck='false' :placeholder='placeholder' role='combobox' aria-autocomplete='list' :aria-expanded='listVisible' :aria-controls='listId + "-options"' :aria-activedescendant='listVisible && activeIndex >= 0 ? optionId(activeIndex) : undefined' :readonly='!allowTyping' :disabled='disabled' @input='allowTyping && onInput($event)' @click='openFromInput' @keydown='onKeydown' />
    <button type='button' class='combo-toggle' tabindex='-1' :aria-label='listVisible ? "收起模型列表" : "展开模型列表"' :aria-expanded='listVisible' :disabled='disabled' @mousedown.prevent @click='toggle'><ChevronDown :size='16' /></button>
    <Teleport v-if='teleportTarget' :to='teleportTarget' :disabled='!teleportTarget'>
      <ul v-if='listVisible' :id='listId + "-options"' ref='list' popover='manual' class='model-combobox-list' role='listbox' aria-label='可选模型' :style='listStyle' :data-placement='layout.placement'>
        <li v-for='(item, index) in shown' :key='item' :id='optionId(index)' :data-index='index' role='option' :aria-selected='item === modelValue' :class='{ selected: item === modelValue, active: index === activeIndex }' @mousedown.prevent @pointermove='activeIndex = index' @click='pick(item)'><span class='mono'>{{ item }}</span><Check v-if='item === modelValue' :size='14' /></li>
      </ul>
    </Teleport>
  </div>
</template>

<style scoped>
.model-combobox { position: relative; flex: 1; min-width: 0; }
.model-combobox input.mono[role="combobox"] { width: 100%; padding-right: 46px; }
.combo-toggle { position: absolute; right: 3px; top: 50%; transform: translateY(-50%); display: grid; place-items: center; width: 36px; height: 34px; border: 0; border-radius: 8px; background: transparent; color: var(--muted); cursor: pointer; }
.combo-toggle:not(:disabled):hover, .open .combo-toggle { color: var(--primary-text); background: var(--primary-soft); }
.combo-toggle svg { transition: transform .18s; }
.open .combo-toggle svg { transform: rotate(180deg); }
.model-combobox-list li { min-height: 38px; }
.model-combobox-list li.active { box-shadow: inset 0 0 0 1px var(--primary); }
.model-combobox-list .mono { min-width: 0; }
.combo-toggle:disabled { cursor: not-allowed; }
</style>

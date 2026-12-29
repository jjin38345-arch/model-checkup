<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, useId } from 'vue'
import { X } from 'lucide-vue-next'
withDefaults(defineProps<{ title: string; busy?: boolean; wide?: boolean }>(), { busy: false, wide: false })
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
const titleId = useId()
// 只有按下和松开都落在遮罩上才关闭：在输入框里拖选文字、松手落到框外时不会误关
let pressedOnBackdrop = false
function onPointerDown(event: PointerEvent) {
  pressedOnBackdrop = event.isPrimary && event.button === 0 && event.target === dialog.value
}
function onBackdropClick(event: MouseEvent, busy: boolean) {
  const close = pressedOnBackdrop && event.target === dialog.value && !busy
  pressedOnBackdrop = false
  if (close) emit('close')
}
onMounted(() => dialog.value?.showModal())
// 主动关闭原生对话框以还原触发它的控件焦点，包括多层确认框。
onBeforeUnmount(() => { if (dialog.value?.open) dialog.value.close?.() })
</script>

<template>
  <dialog ref="dialog" class="modal" :class="{ 'modal-wide': wide }" :aria-labelledby="titleId" :aria-busy="busy"
    @cancel.prevent="!busy && emit('close')" @pointerdown="onPointerDown" @pointercancel="pressedOnBackdrop = false"
    @click="onBackdropClick($event, busy)">
    <div class="modal-head">
      <h2 :id="titleId">{{ title }}</h2>
      <button type="button" class="icon-button" aria-label="关闭对话框" :disabled="busy" @click="emit('close')"><X :size="19" /></button>
    </div>
    <div class="modal-body"><slot /></div>
    <div v-if="$slots.footer" class="modal-foot"><slot name="footer" /></div>
  </dialog>
</template>

<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
withDefaults(defineProps<{ title: string; busy?: boolean; wide?: boolean }>(), { busy: false, wide: false })
const emit = defineEmits<{ close: [] }>()
const dialog = ref<HTMLDialogElement>()
onMounted(() => dialog.value?.showModal())
</script>

<template>
  <dialog ref="dialog" class="modal" :class="{ 'modal-wide': wide }" aria-labelledby="dialog-title" @cancel.prevent="!busy && emit('close')" @click="($event.target === dialog && !busy) && emit('close')">
    <div class="modal-head">
      <h2 id="dialog-title">{{ title }}</h2>
      <button type="button" class="icon-button" aria-label="关闭对话框" :disabled="busy" @click="emit('close')"><X :size="19" /></button>
    </div>
    <div class="modal-body"><slot /></div>
    <div v-if="$slots.footer" class="modal-foot"><slot name="footer" /></div>
  </dialog>
</template>

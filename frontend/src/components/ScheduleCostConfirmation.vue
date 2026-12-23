<script setup lang="ts">
import { ref, watch } from 'vue'
import { AlertTriangle, LoaderCircle, Wallet } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { SchedulePreview } from '../types'
import { number } from '../utils'

const props = defineProps<{ preview: SchedulePreview | null; busy?: boolean; error?: string }>()
const emit = defineEmits<{ confirm: []; cancel: [] }>()
const accepted = ref(false)
watch(() => props.preview, () => { accepted.value = false })
</script>

<template>
  <ModalDialog title="确认启用定时计划" :busy="busy" @close="emit('cancel')">
    <template v-if="preview">
      <div class="alert warning"><Wallet :size="18" /><span>启用后会按固定间隔自动调用模型，可能持续产生服务商费用。锁定、离线或任务繁忙时会跳过，不补跑。</span></div>
      <dl class="confirmation-list">
        <div><dt>计划类型</dt><dd>{{ preview.kind === 'probe' ? '定时探活（每次 1 条短消息）' : '整份重测' }}</dd></div>
        <div v-if="preview.profile_name"><dt>测试连接</dt><dd>{{ preview.profile_name }}</dd></div>
        <div v-if="preview.model"><dt>探活模型</dt><dd class="mono">{{ preview.model }}</dd></div>
        <div><dt>执行频率</dt><dd>每 {{ preview.interval_minutes }} 分钟一次</dd></div>
        <div><dt>单轮请求规模</dt><dd>预计 {{ number(preview.requests) }} 次，最坏 {{ number(preview.worst_requests) }} 次</dd></div>
        <div v-if="preview.confirmation.revision"><dt>来源报告修订</dt><dd class="mono">{{ preview.confirmation.revision.slice(0, 12) }}…</dd></div>
      </dl>
      <details v-if="preview.warnings.length" class="nested-details"><summary>查看费用与重试说明</summary><ul><li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li></ul></details>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <label class="consent"><input v-model="accepted" type="checkbox" :disabled="busy" /><span>我已核对请求量和执行频率，同意按计划发送测试内容并承担可能产生的费用。</span></label>
      <div class="alert info"><AlertTriangle :size="17" /><span>确认只用于本次配置。报告、题目、密钥或频率变化后，需要重新预览确认。</span></div>
    </template>
    <template #footer>
      <button class="button" :disabled="busy" @click="emit('cancel')">返回</button>
      <button class="button primary" :disabled="!accepted || busy" @click="emit('confirm')"><LoaderCircle v-if="busy" class="spin" :size="16" />{{ busy ? '正在保存…' : '确认并启用' }}</button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.confirmation-list { display: grid; gap: 10px; margin: 16px 0; }
.confirmation-list > div { display: grid; grid-template-columns: 110px minmax(0, 1fr); gap: 12px; }
.confirmation-list dt { color: var(--muted); }
.confirmation-list dd { margin: 0; overflow-wrap: anywhere; }
.nested-details { margin: 14px 0; }
.nested-details summary { cursor: pointer; }
.nested-details li { margin: 7px 0; line-height: 1.55; }
.consent { display: flex; align-items: flex-start; gap: 9px; margin: 16px 0; line-height: 1.55; }
.consent input { margin-top: 4px; flex: none; }
@media (max-width: 560px) { .confirmation-list > div { grid-template-columns: 1fr; gap: 2px; } }
</style>

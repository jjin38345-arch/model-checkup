<script setup lang="ts">
import { ref, watch } from 'vue'
import { AlertTriangle, LoaderCircle, Wallet } from 'lucide-vue-next'
import ModalDialog from './ModalDialog.vue'
import type { SchedulePreview } from '../types'
import { number } from '../utils'
import { outputBudget, validSchedulePreview } from '../schedule'

const props = defineProps<{ preview: SchedulePreview | null; name?: string; busy?: boolean; error?: string }>()
const emit = defineEmits<{ confirm: []; cancel: [] }>()
const accepted = ref(false)
watch(() => props.preview, () => { accepted.value = false })
</script>

<template>
  <ModalDialog title="确认启用定时计划" :busy="busy" @close="emit('cancel')">
    <template v-if="preview">
      <div class="alert warning"><Wallet :size="18" /><span>启用后会按固定间隔自动调用模型，可能持续产生服务商费用。锁定、离线或任务繁忙时会跳过，不补跑。</span></div>
      <div class="budget-strip">
        <div><span>每轮最多请求</span><strong>{{ number(preview.worst_requests) }} 次</strong></div>
        <div><span>每轮总输出上限</span><strong>{{ outputBudget(preview.worst_output_tokens) }}</strong></div>
      </div>
      <dl class="confirmation-list">
        <div v-if="name"><dt>计划</dt><dd>{{ name }}</dd></div>
        <div><dt>计划类型</dt><dd>{{ preview.kind === 'probe' ? '定时探活（每次 1 条短消息）' : '整份重测' }}</dd></div>
        <div v-if="preview.profile_name"><dt>测试连接</dt><dd>{{ preview.profile_name }}{{ preview.protocol ? ` · ${preview.protocol}` : '' }}<span v-if="preview.profile" class="cell-sub mono">{{ preview.profile.base_url }}</span></dd></div>
        <div v-if="preview.model"><dt>探活模型</dt><dd class="mono">{{ preview.model }}</dd></div>
        <div><dt>执行频率</dt><dd>每 {{ preview.interval_minutes }} 分钟一次</dd></div>
        <div><dt>基础请求</dt><dd>{{ number(preview.requests) }} 次；上限包含允许的重试和补采</dd></div>
        <template v-if="'models' in preview.config">
          <div><dt>参与模型</dt><dd class="mono">{{ preview.config.models.join('、') }}</dd></div>
          <div><dt>测试内容</dt><dd>{{ preview.config.case_ids.length }} 题 · 每题 {{ preview.config.repeats }} 轮</dd></div>
          <div v-if="preview.config.judge"><dt>额外裁判</dt><dd class="mono">{{ preview.config.judge.model }}<span v-if="preview.judge_profile" class="cell-sub">{{ preview.judge_profile.name }} · {{ preview.judge_profile.protocol }} · {{ preview.judge_profile.base_url }}</span></dd></div>
        </template>
        <div v-if="preview.case_limits?.['svg.pelican'] != null"><dt>鹈鹕单次上限</dt><dd>{{ outputBudget(preview.case_limits?.['svg.pelican']) }}</dd></div>
        <div v-if="preview.confirmation?.revision"><dt>预览修订</dt><dd class="mono">{{ preview.confirmation.revision.slice(0, 12) }}…</dd></div>
      </dl>
      <details v-if="preview.case_limits && Object.keys(preview.case_limits).length" class="nested-details"><summary>核对各题单次输出上限</summary>
        <ul><li v-for="(limit, id) in preview.case_limits" :key="id"><span class="mono">{{ id }}</span> · {{ outputBudget(limit) }}</li></ul>
      </details>
      <details v-if="preview.warnings.length" class="nested-details"><summary>查看费用与重试说明</summary><ul><li v-for="warning in preview.warnings" :key="warning">{{ warning }}</li></ul></details>
      <div v-if="error" class="alert error" role="alert">{{ error }}</div>
      <div v-if="!validSchedulePreview(preview)" class="alert error" role="alert">额度、频率或预览修订不完整。请返回并重新预览。</div>
      <label class="consent"><input v-model="accepted" type="checkbox" :disabled="busy || !!error || !validSchedulePreview(preview)" /><span>我已核对请求量、输出额度和执行频率，同意按计划发送测试内容并承担可能产生的费用。</span></label>
      <div class="alert info"><AlertTriangle :size="17" /><span>只确认本次配置。连接、题目或额度变化后，计划会暂停等待确认，不自动提额。</span></div>
    </template>
    <template #footer>
      <button class="button" :disabled="busy" @click="emit('cancel')">返回</button>
      <button class="button primary" :disabled="!accepted || busy || !!error || !validSchedulePreview(preview)" @click="emit('confirm')"><LoaderCircle v-if="busy" class="spin" :size="16" />{{ busy ? '正在保存…' : '确认并启用' }}</button>
    </template>
  </ModalDialog>
</template>

<style scoped>
.budget-strip { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(140px, 100%), 1fr)); gap: 12px; padding: 14px; background: linear-gradient(115deg, var(--primary-soft), var(--surface-subtle)); border-radius: var(--radius-sm, 10px); margin-block: 12px; }
.budget-strip span { color: var(--muted); font-size: calc(12px * var(--font-scale, 1)); }
.budget-strip strong { display: block; color: var(--primary-text); margin-top: 5px; font-variant-numeric: tabular-nums; overflow-wrap: anywhere; }
.nested-details li { overflow-wrap: anywhere; }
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

<script setup lang="ts">
import { computed, nextTick, ref } from 'vue'
import { ArrowRight, CircleAlert, KeyRound, LoaderCircle, LockKeyhole } from 'lucide-vue-next'
import { api } from '../api'
import { errorMessage } from '../utils'
import PasswordRules from './PasswordRules.vue'
import PulseDial from './ui/PulseDial.vue'

const props = defineProps<{ configured: boolean }>()
const emit = defineEmits<{ unlocked: [] }>()
const field = ref<HTMLInputElement>()
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const error = ref('')
const mismatch = computed(() => !props.configured && !!confirm.value && password.value !== confirm.value)
const canSubmit = computed(() => {
  const value = password.value
  if (busy.value || !value) return false
  return props.configured || (value.length >= 12 && /[A-Za-z]/.test(value) && /[0-9]/.test(value) && value === confirm.value)
})
async function submit() {
  if (!canSubmit.value) return
  busy.value = true
  error.value = ''
  const secret = password.value
  password.value = confirm.value = ''
  try {
    await api.authenticate(secret, !props.configured)
    emit('unlocked')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
  if (error.value) { await nextTick(); field.value?.focus() }
}
</script>

<template>
  <main class="auth-layout">
    <div class="auth-intro">
      <div class="auth-dial"><PulseDial /></div>
      <p class="auth-title">先看请求预算，<br /><span>再用回答验证。</span></p>
      <p class="auth-lead">按题目查看结果，比较不同模型的表现。<br />不合成一个 IQ 分数。</p>
    </div>
    <section class="auth-card panel" aria-labelledby="auth-title">
      <span class="auth-lock"><LockKeyhole v-if="configured" :size="24" /><KeyRound v-else :size="24" /></span>
      <h1 id="auth-title">{{ configured ? '解锁你的工作台' : '创建本地保险箱' }}</h1>
      <p class="muted small">{{ configured ? '输入本机保险箱的独立口令，不是 API 密钥。' : '设置独立口令，加密保存在本机的 API 密钥。' }}</p>
      <form :aria-busy="busy" @submit.prevent="submit">
        <label for="vault-password">{{ configured ? '独立口令' : '设置独立口令' }}</label>
        <input id="vault-password" ref="field" v-model="password" type="password" :autocomplete="configured ? 'current-password' : 'new-password'"
          :minlength="configured ? 1 : 12" maxlength="128" :placeholder="configured ? '输入保险箱口令' : '至少 12 位，包含字母和数字'"
          :aria-describedby="error ? 'vault-error' : configured ? undefined : 'vault-rules'" :disabled="busy" required autofocus />
        <template v-if="!configured">
          <PasswordRules id="vault-rules" :value="password" />
          <label for="vault-confirm">确认口令</label>
          <input id="vault-confirm" v-model="confirm" type="password" autocomplete="new-password" placeholder="再次输入口令"
            :aria-invalid="mismatch" :aria-describedby="mismatch ? 'vault-mismatch' : undefined" maxlength="128" required :disabled="busy" />
          <p v-if="mismatch" id="vault-mismatch" class="field-error" role="status">两次输入的口令不一致。</p>
        </template>
        <div v-if="error" id="vault-error" class="alert error" role="alert"><CircleAlert :size="17" />{{ error }}</div>
        <button class="button primary auth-submit" type="submit" :disabled="!canSubmit">
          <template v-if="busy"><LoaderCircle class="spin" :size="18" />{{ configured ? '正在解锁…' : '正在创建…' }}</template>
          <template v-else>{{ configured ? '解锁工作台' : '创建并进入工作台' }}<ArrowRight :size="18" /></template>
        </button>
      </form>
      <div class="auth-privacy">
        <p>测试记录以明文保存在本机。模型请求会发往所选服务，可能产生费用。</p>
        <p v-if="configured">解锁后，已启用的定时计划可按期执行。</p>
      </div>
    </section>
  </main>
</template>

<style scoped>
.auth-layout {
  display: grid; grid-template-columns: minmax(0, 1fr) minmax(370px, .94fr); gap: clamp(40px, 7vw, 100px);
  align-items: center; width: min(100%, 1100px); padding: clamp(24px, 5vh, 60px) clamp(16px, 4vw, 48px); margin: auto;
}
.auth-intro { padding-left: clamp(0px, 3vw, 44px); }
.auth-dial { width: clamp(120px, 15vw, 180px); margin: 0 0 30px -6px; }
.auth-title { font-size: clamp(30px, calc(36px * var(--font-scale)), 52px); font-weight: 700; line-height: 1.4; letter-spacing: -.035em; }
.auth-title span { color: var(--primary-text); }
.auth-lead { margin-top: 18px; color: var(--muted-on-tint); font-size: calc(13px * var(--font-scale)); }
.auth-card { padding: clamp(24px, 3.4vw, 42px); border-radius: 26px; box-shadow: var(--shadow-lift); animation: page-reveal .38s var(--ease-out); }
.auth-lock { display: grid; place-items: center; width: 48px; height: 48px; margin-bottom: 20px; border-radius: 16px; background: var(--primary-soft); color: var(--primary-text); }
.auth-card h1 { font-size: calc(22px * var(--font-scale)); margin-bottom: 6px; }
.auth-card form { margin-top: 24px; }
.auth-card input { min-height: 46px; }
.auth-card :deep(.password-rules) { margin-block: 12px 16px; }
.auth-submit { width: 100%; margin-top: 20px; min-height: 48px; }
.auth-privacy { margin-top: 24px; padding-top: 18px; border-top: 1px solid var(--border); font-size: calc(11.5px * var(--font-scale)); color: var(--muted); }
.auth-privacy p + p { margin-top: .3em; }
@media (max-width: 800px) {
  .auth-layout { grid-template-columns: minmax(0, 1fr); max-width: 510px; }
  .auth-intro { display: none; }
  .auth-card { padding: clamp(18px, 6vw, 30px); border-radius: 22px; }
  .auth-card h1 { font-size: calc(20px * var(--font-scale)); }
}
</style>

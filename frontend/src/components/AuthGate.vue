<script setup lang="ts">
import { computed, ref } from 'vue'
import { ArrowRight, Check, KeyRound, LockKeyhole, ShieldCheck, Terminal, LoaderCircle } from 'lucide-vue-next'
import { api } from '../api'
import { errorMessage } from '../utils'
import PasswordRules from './PasswordRules.vue'
const props = defineProps<{ configured: boolean }>()
const emit = defineEmits<{ unlocked: [] }>()
const password = ref('')
const confirm = ref('')
const busy = ref(false)
const error = ref('')
const strongEnough = (v: string) => v.length >= 12 && /[A-Za-z]/.test(v) && /[0-9]/.test(v)
const canSubmit = computed(() => !busy.value && (props.configured ? password.value.length >= 1 : strongEnough(password.value) && password.value === confirm.value))
async function submit() {
  if (!canSubmit.value) return
  busy.value = true
  error.value = ''
  const secret = password.value
  password.value = ''
  confirm.value = ''
  try { await api.authenticate(secret, !props.configured); emit('unlocked') }
  catch (e) { error.value = errorMessage(e) }
  finally { busy.value = false }
}
</script>

<template>
  <main class="auth-layout">
    <section class="auth-intro">
      <span class="eyebrow"><span class="status-dot" /> LOCAL WORKSPACE</span>
      <h1>给模型做一次<br /><span>有据可查的检测。</span></h1>
      <p class="auth-lead">连接你自己的 API，按能力分项测试。<br />不造一个 IQ 数字，把判断留给真实结果。</p>
      <div class="auth-features">
        <div><span class="feature-icon"><KeyRound :size="19" /></span><div><strong>你的密钥，仅在本地管理</strong><p>手动添加命名 API 密钥，独立口令加密保存。</p></div></div>
        <div><span class="feature-icon"><ShieldCheck :size="19" /></span><div><strong>每次调用，都由你确认</strong><p>先预览模型、题目和调用规模，再明确开始。</p></div></div>
        <div><span class="feature-icon"><Terminal :size="19" /></span><div><strong>结果可复核，而不是黑盒结论</strong><p>保留回答、性能和评审记录；生成的代码不会执行。</p></div></div>
      </div>
      <div class="local-note"><span class="status-dot" /> 本地工作台 · 回环地址</div>
    </section>
    <section class="auth-card panel">
      <span class="auth-lock"><LockKeyhole :size="25" /></span>
      <h2>{{ configured ? '解锁你的工作台' : '创建本地密钥保险箱' }}</h2>
      <p class="muted">{{ configured ? '输入独立口令，继续你的模型评估。' : '首次使用，先设置一个只属于此工作台的口令。' }}</p>
      <form @submit.prevent="submit">
        <label for="vault-password">{{ configured ? '独立口令' : '设置独立口令' }}</label>
        <input id="vault-password" v-model="password" type="password" :autocomplete="configured ? 'current-password' : 'new-password'" :minlength="configured ? 1 : 12" maxlength="128" :placeholder="configured ? '输入保险箱口令' : '至少 12 位，包含字母和数字'" required :disabled="busy" autofocus />
        <PasswordRules v-if="!configured" :value="password" />
        <template v-if="!configured">
          <label for="vault-confirm">确认口令</label>
          <input id="vault-confirm" v-model="confirm" type="password" autocomplete="new-password" placeholder="再次输入口令" maxlength="128" required :disabled="busy" />
          <p v-if="confirm && password !== confirm" class="field-error">两次输入的口令不一致。</p>
        </template>
        <div v-if="error" class="alert error" role="alert">{{ error }}</div>
        <button class="button primary auth-submit" type="submit" :disabled="!canSubmit"><LoaderCircle v-if="busy" class="spin" :size="17" /><template v-else>{{ configured ? '解锁工作台' : '创建并进入工作台' }}<ArrowRight :size="17" /></template></button>
      </form>
      <div class="auth-privacy"><Check :size="15" /><p>这是独立的本地评估工作台，不收集模型服务的账号密码。口令仅用于本地保险箱，不会存入浏览器存储。</p></div>
      <p v-if="!configured" class="small muted">请妥善保管口令。测试内容会发送给所选模型服务；“本地保存”不代表模型调用离线。</p>
    </section>
  </main>
</template>

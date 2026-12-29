<script setup lang="ts">
// 未传进度时只画工作台标志，不伪造指标；真实百分比由外层同时以文字提供。
defineProps<{ progress?: number }>()
</script>

<template>
  <div class="pulse-dial" aria-hidden="true">
    <svg viewBox="0 0 200 200" fill="none" stroke="currentColor" class="dial-ruler">
      <circle cx="100" cy="100" r="94" pathLength="120" stroke-dasharray=".25 1.75" stroke-width="5" opacity=".46" />
      <circle cx="100" cy="100" r="80" stroke-width="4" opacity=".16" />
      <circle v-if="progress != null" cx="100" cy="100" r="80" pathLength="100" stroke-linecap="round"
        stroke-width="5" stroke-dasharray="100" :stroke-dashoffset="100 - progress" transform="rotate(-90 100 100)" class="dial-value" />
      <g v-else class="dial-orbit">
        <path d="M20 100A80 80 0 0 1 100 20" stroke-linecap="round" stroke-width="2.5" />
        <circle cx="100" cy="20" r="5" fill="currentColor" />
        <circle cx="100" cy="180" r="3" fill="currentColor" opacity=".6" />
      </g>
    </svg>
    <div class="hero-emblem">
      <svg v-if="progress == null" viewBox="0 0 96 72" fill="none" stroke="currentColor" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
        <path d="M6 38H26L38 8L54 64L66 32L71 38H90" />
      </svg>
      <strong v-else>{{ Math.floor(progress) }}<small>%</small></strong>
    </div>
  </div>
</template>

<style scoped>
.pulse-dial { position: relative; width: 100%; aspect-ratio: 1; color: var(--primary); container-type: inline-size; }
.dial-ruler { width: 100%; height: 100%; position: absolute; inset: 0; overflow: visible; }
.dial-value { transition: stroke-dashoffset .65s var(--ease-out); }
.dial-orbit { transform-origin: 100px 100px; animation: orbit 28s linear infinite; }
.hero-emblem {
  position: absolute; inset: 20%; border-radius: 50%; display: grid; place-items: center;
  border: 1px solid color-mix(in srgb, var(--surface) 90%, var(--primary));
  background: linear-gradient(145deg, var(--surface), color-mix(in srgb, var(--surface) 80%, var(--primary-soft)));
  box-shadow: 0 14px 32px color-mix(in srgb, var(--primary) 19%, transparent), inset 0 -4px 8px color-mix(in srgb, var(--primary) 4%, transparent);
}
.hero-emblem::before { content: ''; position: absolute; inset: 0; border: 1.5px solid currentColor; border-radius: inherit; opacity: 0; animation: ripple 3s ease-out infinite; }
.hero-emblem svg { width: 69%; animation: heartbeat 3s ease infinite; }
.hero-emblem strong { font-size: 18cqi; font-weight: 650; color: var(--primary-text); font-variant-numeric: tabular-nums; }
.hero-emblem small { font-size: .6em; margin-left: .05em; }
@keyframes orbit { to { transform: rotate(360deg); } }
@keyframes heartbeat { 0%, 28%, 100% { transform: scale(1); } 9% { transform: scale(1.16); } 15% { transform: scale(.97); } 22% { transform: scale(1.09); } }
@keyframes ripple { 0% { opacity: .5; } 58%, 100% { transform: scale(1.34); opacity: 0; } }
</style>

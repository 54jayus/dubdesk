<script setup lang="ts">
import { nextTick, ref, watch } from 'vue'
import { confirmState, dismissToast, toasts } from '../ui'

const checked = ref(false)
const okBtn = ref<HTMLButtonElement | null>(null)

watch(confirmState, async (s) => {
  if (!s) return
  checked.value = false
  await nextTick()
  okBtn.value?.focus()
})

function close(ok: boolean) {
  const s = confirmState.value
  if (!s) return
  confirmState.value = null
  s.resolve({ ok, checked: checked.value })
}
</script>

<template>
  <div class="toasts" role="status" aria-live="polite">
    <TransitionGroup name="fade">
      <div v-for="t in toasts" :key="t.id" class="toast" :class="t.kind">
        <span class="dot" />
        <span class="text">{{ t.text }}</span>
        <button v-if="t.action" class="btn small" @click="t.action.run(); dismissToast(t.id)">{{ t.action.label }}</button>
        <button class="x" aria-label="关闭" @click="dismissToast(t.id)">×</button>
      </div>
    </TransitionGroup>
  </div>

  <Transition name="fade">
    <div v-if="confirmState" class="overlay" @mousedown.self="close(false)" @keydown.esc="close(false)">
      <div class="dialog card" role="alertdialog" aria-modal="true" :aria-label="confirmState.title">
        <h2>{{ confirmState.title }}</h2>
        <p v-if="confirmState.message" class="muted">{{ confirmState.message }}</p>
        <label v-if="confirmState.checkbox" class="check small"><input v-model="checked" type="checkbox" /> {{ confirmState.checkbox }}</label>
        <div class="row actions">
          <button class="btn" @click="close(false)">{{ confirmState.cancelText ?? '取消' }}</button>
          <button ref="okBtn" class="btn" :class="confirmState.danger ? 'danger solid' : 'primary'" @click="close(true)">
            {{ confirmState.confirmText ?? '确定' }}
          </button>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.toasts { position: fixed; right: 24px; bottom: 24px; z-index: 100; display: flex; flex-direction: column; gap: 8px; align-items: flex-end; pointer-events: none; }
.toast { pointer-events: auto; display: flex; align-items: center; gap: 10px; min-width: 240px; max-width: 440px; padding: 10px 12px 10px 14px; border-radius: var(--radius); background: var(--ink); color: var(--ink-contrast); box-shadow: var(--shadow-pop); font-size: 13.5px; }
.toast .text { flex: 1; }
.toast .dot { width: 7px; height: 7px; border-radius: 50%; background: #7fc48a; flex: none; }
.toast.error .dot { background: #f0776c; }
.toast.info .dot { background: #8cc4b1; }
.toast .btn { background: transparent; color: inherit; border-color: rgba(127, 127, 127, 0.5); }
.toast .x { border: none; background: none; color: inherit; opacity: 0.6; cursor: pointer; font-size: 16px; padding: 0 2px; }
.toast .x:hover { opacity: 1; }
.overlay { position: fixed; inset: 0; z-index: 90; background: rgba(15, 15, 13, 0.32); backdrop-filter: blur(2px); display: grid; place-items: center; padding: 16px; }
.dialog { width: 440px; max-width: 100%; padding: 24px 24px 20px; box-shadow: var(--shadow-pop); display: flex; flex-direction: column; gap: 12px; }
.dialog p { margin: 0; white-space: pre-line; }
.actions { justify-content: flex-end; margin-top: 8px; }
</style>

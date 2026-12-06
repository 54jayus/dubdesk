<script setup lang="ts">
import { nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { confirmState, dismissToast, toasts } from '../ui'

const checked = ref(false)
const dialogEl = ref<HTMLElement | null>(null)
const cancelBtn = ref<HTMLButtonElement | null>(null)
const okBtn = ref<HTMLButtonElement | null>(null)
let previousFocus: HTMLElement | null = null
let prevOverflow = ''

function focusables(): HTMLElement[] {
  if (!dialogEl.value) return []
  return Array.from(
    dialogEl.value.querySelectorAll<HTMLElement>('button:not(:disabled), input:not(:disabled), [tabindex]:not([tabindex="-1"])'),
  )
}

function onKeydown(e: KeyboardEvent) {
  if (!confirmState.value) return
  if (e.key === 'Escape') {
    e.preventDefault()
    close(false)
    return
  }
  if (e.key === 'Tab') {
    const items = focusables()
    if (!items.length) return
    const first = items[0]
    const last = items[items.length - 1]
    if (e.shiftKey && document.activeElement === first) {
      e.preventDefault()
      last.focus()
    } else if (!e.shiftKey && document.activeElement === last) {
      e.preventDefault()
      first.focus()
    }
  }
}

function cleanupModal() {
  document.removeEventListener('keydown', onKeydown)
  document.body.style.overflow = prevOverflow
  if (previousFocus && document.contains(previousFocus)) {
    previousFocus.focus()
  }
  previousFocus = null
}

watch(confirmState, async (s, prev) => {
  if (s) {
    if (!prev) {
      previousFocus = document.activeElement as HTMLElement | null
      prevOverflow = document.body.style.overflow
      document.body.style.overflow = 'hidden'
      document.addEventListener('keydown', onKeydown)
    }
    checked.value = false
    await nextTick()
    // 破坏性操作默认聚焦「取消」，避免误按回车/空格造成不可逆删除
    ;(s.danger ? cancelBtn.value : okBtn.value)?.focus()
  } else if (prev) {
    cleanupModal()
  }
})

onBeforeUnmount(() => {
  if (confirmState.value) cleanupModal()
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
    <div v-if="confirmState" class="overlay" @mousedown.self="close(false)">
      <div ref="dialogEl" class="dialog card" role="alertdialog" aria-modal="true" :aria-label="confirmState.title">
        <h2>{{ confirmState.title }}</h2>
        <p v-if="confirmState.message" class="muted">{{ confirmState.message }}</p>
        <label v-if="confirmState.checkbox" class="check small"><input v-model="checked" type="checkbox" /> {{ confirmState.checkbox }}</label>
        <div class="row actions">
          <button ref="cancelBtn" class="btn" @click="close(false)">{{ confirmState.cancelText ?? '取消' }}</button>
          <button ref="okBtn" class="btn" :class="confirmState.danger ? 'danger solid' : 'primary'" @click="close(true)">
            {{ confirmState.confirmText ?? '确定' }}
          </button>
        </div>
      </div>
    </div>
  </Transition>
</template>

<style scoped>
.toasts { position: fixed; right: 24px; bottom: 24px; z-index: 100; display: flex; flex-direction: column; gap: 8px; align-items: flex-end; pointer-events: none; max-width: calc(100vw - 32px); }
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
@media (max-width: 760px) {
  .toasts { right: 16px; bottom: 16px; left: 16px; align-items: stretch; }
  .toast { min-width: 0; max-width: none; }
}
</style>

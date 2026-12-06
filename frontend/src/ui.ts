/** 全局提示（toast）、确认对话框和主题。替代浏览器自带的 alert / confirm。 */
import { reactive, ref, watch } from 'vue'

export interface Toast {
  id: number
  kind: 'ok' | 'error' | 'info'
  text: string
  action?: { label: string; run: () => void }
}

export const toasts = reactive<Toast[]>([])
let seq = 0

export function toast(text: string, kind: Toast['kind'] = 'ok', opts: { action?: Toast['action']; ms?: number } = {}) {
  const id = ++seq
  toasts.push({ id, kind, text, action: opts.action })
  const ms = opts.ms ?? (kind === 'error' ? 8000 : opts.action ? 8000 : 3500)
  setTimeout(() => dismissToast(id), ms)
}

export function dismissToast(id: number) {
  const i = toasts.findIndex((t) => t.id === id)
  if (i >= 0) toasts.splice(i, 1)
}

export interface ConfirmOptions {
  title: string
  message?: string
  confirmText?: string
  cancelText?: string
  danger?: boolean
  /** 额外的复选项，例如「覆盖已存在的词条」 */
  checkbox?: string
}

export const confirmState = ref<(ConfirmOptions & { resolve: (v: { ok: boolean; checked: boolean }) => void }) | null>(null)

/** 打开确认框。返回是否确认；带 checkbox 时用 confirmEx 取勾选状态 */
export function confirmEx(opts: ConfirmOptions): Promise<{ ok: boolean; checked: boolean }> {
  confirmState.value?.resolve({ ok: false, checked: false })
  return new Promise((resolve) => {
    confirmState.value = { ...opts, resolve }
  })
}

export async function confirmDialog(opts: ConfirmOptions): Promise<boolean> {
  return (await confirmEx(opts)).ok
}

// ---- 主题 ----
export type Theme = 'system' | 'light' | 'dark'
const media = window.matchMedia('(prefers-color-scheme: dark)')
export const theme = ref<Theme>((localStorage.getItem('dubdesk.theme') as Theme) || 'system')

function applyTheme() {
  const dark = theme.value === 'dark' || (theme.value === 'system' && media.matches)
  document.documentElement.dataset.theme = dark ? 'dark' : 'light'
}
watch(theme, (t) => {
  localStorage.setItem('dubdesk.theme', t)
  applyTheme()
})
media.addEventListener('change', applyTheme)
applyTheme()

export async function copyText(text: string, label = '已复制') {
  try {
    await navigator.clipboard.writeText(text)
  } catch {
    // 非 HTTPS 的局域网地址下没有 clipboard API，退回到选中复制
    const ta = document.createElement('textarea')
    ta.value = text
    ta.style.position = 'fixed'
    ta.style.opacity = '0'
    document.body.appendChild(ta)
    ta.select()
    document.execCommand('copy')
    ta.remove()
  }
  toast(label)
}

export { pinyinMarks, toneMark } from './pinyin'

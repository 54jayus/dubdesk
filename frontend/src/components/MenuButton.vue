<script setup lang="ts">
// 小型下拉菜单：点按钮展开，点外面、按 Esc 或选中一项后收起
import { onBeforeUnmount, ref, watch } from 'vue'

export interface MenuItem {
  label: string
  run: () => void
  danger?: boolean
  disabled?: boolean
  title?: string
}

defineOptions({ inheritAttrs: false })

const props = withDefaults(defineProps<{ items: MenuItem[]; label?: string; ariaLabel?: string; align?: 'left' | 'right'; disabled?: boolean }>(), {
  label: '⋯',
  ariaLabel: '更多操作',
  align: 'right',
  disabled: false,
})

const open = ref(false)
const root = ref<HTMLElement | null>(null)

function onDoc(e: Event) {
  if (root.value && !root.value.contains(e.target as Node)) open.value = false
}
function onKey(e: KeyboardEvent) {
  if (e.key === 'Escape') open.value = false
}
watch(open, (v) => {
  if (v) {
    document.addEventListener('pointerdown', onDoc)
    document.addEventListener('keydown', onKey)
  } else {
    document.removeEventListener('pointerdown', onDoc)
    document.removeEventListener('keydown', onKey)
  }
})
onBeforeUnmount(() => (open.value = false))

function pick(item: MenuItem) {
  if (item.disabled) return
  open.value = false
  item.run()
}
</script>

<template>
  <div ref="root" class="menu-wrap">
    <button
      type="button"
      class="btn small"
      v-bind="$attrs"
      :aria-label="props.ariaLabel"
      aria-haspopup="menu"
      :aria-expanded="open"
      :disabled="props.disabled"
      @click.prevent.stop="open = !open"
    >{{ props.label }}</button>
    <ul v-if="open" class="menu" :class="props.align" role="menu">
      <li v-for="item in props.items" :key="item.label" role="none">
        <button
          type="button"
          role="menuitem"
          :class="{ danger: item.danger }"
          :disabled="item.disabled"
          :title="item.title"
          @click.stop="pick(item)"
        >{{ item.label }}</button>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.menu-wrap { position: relative; display: inline-flex; }
.menu {
  position: absolute; top: calc(100% + 4px); z-index: 20; min-width: 140px; margin: 0; padding: 4px; list-style: none;
  background: var(--surface); border: 1px solid var(--border-strong); border-radius: var(--radius-s); box-shadow: 0 6px 24px rgb(0 0 0 / 12%);
}
.menu.right { right: 0; }
.menu.left { left: 0; }
.menu button {
  display: block; width: 100%; text-align: left; white-space: nowrap; padding: 6px 10px; border: 0; border-radius: 4px;
  background: none; color: var(--text); font: inherit; font-size: 13.5px; cursor: pointer;
}
.menu button:hover:not(:disabled), .menu button:focus-visible { background: var(--surface-2); }
.menu button:disabled { color: var(--faint); cursor: default; }
.menu button.danger { color: var(--danger); }
</style>

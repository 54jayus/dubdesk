<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, type Health, type SystemStatus } from './api/client'
import UiLayer from './components/UiLayer.vue'
import { usePolling } from './composables'
import { resetAuthCheck } from './router'
import { theme, type Theme } from './ui'

const route = useRoute()
const router = useRouter()
const ready = ref(false)
const health = ref<Health | null>(null)
const offline = ref(false)
const status = ref<SystemStatus | null>(null)

const errorCount = computed(() => status.value?.alerts.filter((a) => a.level === 'error').length ?? 0)
const alertCount = computed(() => status.value?.alerts.length ?? 0)
const defaultEngine = computed(() => status.value?.engines.find((e) => e.is_default) ?? null)
const bare = computed(() => !ready.value || route.name === 'login')

const NAV = [
  { to: '/groups', label: '项目', match: ['groups', 'group', 'projects', 'project'] },
  { to: '/voices', label: '音色', match: ['voices'] },
  { to: '/dictionary', label: '发音词典', match: ['dictionary'] },
  { to: '/settings', label: '设置', match: ['settings'] },
  { to: '/system', label: '系统', match: ['system'] },
]
const active = (m: string[]) => m.includes(String(route.name))

// 当前页指示点在导航项之间滑动
const sidebarEl = ref<HTMLElement | null>(null)
const navEl = ref<HTMLElement | null>(null)
const glide = ref({ x: 0, y: 0, w: 18, show: false })
const glideAnim = ref(false) // 第一次定位不做动画，之后切换页面才滑动

function syncBarHeight() {
  if (!sidebarEl.value) return
  document.documentElement.style.setProperty('--mobile-bar-h', `${sidebarEl.value.offsetHeight}px`)
}

async function moveGlide() {
  await nextTick()
  syncBarHeight()
  const a = navEl.value?.querySelector<HTMLElement>('a.on')
  glide.value = a
    ? { x: a.offsetLeft, y: a.offsetTop + a.offsetHeight / 2, w: a.offsetWidth, show: true }
    : { ...glide.value, show: false }
  if (a && !glideAnim.value) requestAnimationFrame(() => requestAnimationFrame(() => (glideAnim.value = true)))
}
watch(() => [route.name, ready.value], moveGlide)

const THEMES: { id: Theme; label: string }[] = [
  { id: 'system', label: '跟随系统' },
  { id: 'light', label: '浅色' },
  { id: 'dark', label: '深色' },
]

async function loadHealth() {
  if (!ready.value) return
  try {
    health.value = await api.health()
    offline.value = false
  } catch {
    offline.value = true
    return
  }
  if (bare.value) return
  try {
    status.value = await api.system.status()
  } catch {
    /* 未登录时忽略 */
  }
}

const healthPoll = usePolling(loadHealth, 30_000, { pauseWhenHidden: true })

async function logout() {
  await api.logout()
  resetAuthCheck()
  status.value = null
  router.push({ name: 'login' })
}

// 换页面时刷新一次，例如在「系统」页备份后，侧栏提醒立即更新
watch(() => route.fullPath, () => {
  if (ready.value) healthPoll.trigger()
})

onMounted(async () => {
  window.addEventListener('resize', moveGlide)
  await router.isReady()
  ready.value = true
  await loadHealth()
  await moveGlide()
  healthPoll.start()
})

onBeforeUnmount(() => {
  window.removeEventListener('resize', moveGlide)
})
</script>

<template>
  <a href="#main" class="sr-only skip-link">跳到正文</a>
  <div v-if="!bare" class="shell">
    <aside ref="sidebarEl" class="sidebar">
      <div class="brand-wrap">
        <router-link to="/groups" class="brand">DubDesk</router-link>
        <div class="tagline">AI 配音工作台</div>
      </div>

      <nav ref="navEl" aria-label="主导航">
        <span
          class="glide"
          :class="{ show: glide.show, anim: glideAnim }"
          :style="{ '--gx': glide.x + 'px', '--gy': glide.y + 'px', '--gw': glide.w + 'px' }"
          aria-hidden="true"
        />
        <router-link v-for="n in NAV" :key="n.to" :to="n.to" :class="{ on: active(n.match) }">{{ n.label }}</router-link>
      </nav>

      <div class="foot">
        <div class="status small">
          <div v-if="offline" class="st bad">服务端未连接</div>
          <template v-else-if="health">
            <div v-if="health.dev_no_auth" class="st warnish" title="当前以 DEV_NO_AUTH 调试模式运行，仅本机免口令">调试免密（本机）</div>
            <div class="st" :class="defaultEngine?.loaded ? 'good' : ''"
              :title="defaultEngine?.loaded ? '模型已在显存中' : '模型未加载：下次生成时自动加载，需要等 1–4 分钟'">
              {{ defaultEngine?.name ?? health.default_engine }} · {{ defaultEngine?.loaded ? '已加载' : '未加载' }}
            </div>
            <router-link v-if="alertCount" to="/system" class="st" :class="errorCount ? 'bad' : 'warnish'"
              :title="status!.alerts.map((a) => a.message).join('；')">{{ alertCount }} 条提醒</router-link>
            <div v-if="!health.ffmpeg" class="st bad">缺少 ffmpeg</div>
          </template>
        </div>
        <router-link
          to="/architecture"
          class="foot-link small"
          :class="{ on: route.name === 'architecture' }"
          title="查看 DubDesk 工作流、系统架构与技术框架"
        >
          <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
            <rect x="2" y="2" width="4.5" height="4.5" rx="1" />
            <rect x="9.5" y="2" width="4.5" height="4.5" rx="1" />
            <rect x="5.75" y="9.5" width="4.5" height="4.5" rx="1" />
            <path d="M4.25 6.5V8h7.5V6.5M8 8v1.5" />
          </svg>
          <span>原理与架构</span>
        </router-link>
        <div class="row tools">
          <select v-model="theme" class="theme" aria-label="外观">
            <option v-for="t in THEMES" :key="t.id" :value="t.id">{{ t.label }}</option>
          </select>
          <button v-if="health?.auth_required" class="btn small ghost" @click="logout">退出</button>
        </div>
      </div>
    </aside>
    <main id="main" class="main">
      <router-view v-slot="{ Component, route: r }">
        <Transition name="page" mode="out-in"><component :is="Component" :key="r.name === 'project' || r.name === 'group' ? r.fullPath : r.name" /></Transition>
      </router-view>
    </main>
  </div>
  <router-view v-else-if="ready" />
  <UiLayer />
</template>

<style scoped>
.shell { display: grid; grid-template-columns: var(--sidebar-w) 1fr; min-height: 100vh; }
.sidebar { position: sticky; top: 0; height: 100vh; display: flex; flex-direction: column; padding: 36px 24px 20px 32px; border-right: 1px solid var(--border); background: var(--bg); }
.brand { font-family: var(--font-serif); font-size: 26px; color: var(--text); letter-spacing: -0.01em; line-height: 1.2; }
.brand:hover { text-decoration: none; }
.tagline { color: var(--faint); font-size: 12px; margin-top: 4px; letter-spacing: 0.08em; }
nav { display: flex; flex-direction: column; gap: 2px; margin-top: 40px; position: relative; }
.glide { position: absolute; left: -16px; top: 0; width: 6px; height: 6px; margin-top: -3px; border-radius: 50%; background: var(--text); opacity: 0; transform: translateY(var(--gy)); }
.glide.anim { transition: transform 0.36s var(--ease-glide), opacity 0.2s; }
.glide.show { opacity: 1; }
nav a { font-family: var(--font-serif); font-size: 17px; color: var(--muted); padding: 5px 0; position: relative; }
nav a:hover { color: var(--text); text-decoration: none; }
nav a.on { color: var(--text); }
.foot { margin-top: auto; display: flex; flex-direction: column; gap: 10px; }
.foot-link {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 5px 8px; margin: 0 -8px; border-radius: var(--radius-s);
  color: var(--muted); transition: background 0.15s, color 0.15s;
}
.foot-link:hover { background: var(--surface-2); color: var(--text); text-decoration: none; }
.foot-link.on { background: var(--accent-soft); color: var(--accent); font-weight: 500; }
.status { display: flex; flex-direction: column; gap: 4px; }
.st { color: var(--muted); display: flex; align-items: center; gap: 6px; }
.st::before { content: ''; width: 6px; height: 6px; border-radius: 50%; background: var(--faint); flex: none; }
.st.good::before { background: var(--ok); }
.st.bad { color: var(--danger); }
.st.bad::before { background: var(--danger); }
.st.warnish { color: var(--warn); }
.st.warnish::before { background: var(--warn); }
.tools { gap: 4px; flex-wrap: nowrap; }
.theme { padding: 3px 6px; font-size: 12.5px; background: transparent; border-color: transparent; color: var(--muted); }
.theme:hover { border-color: var(--border); }
.main { min-width: 0; }

@media (max-width: 860px) {
  .shell { grid-template-columns: 1fr; }
  .sidebar {
    position: sticky; z-index: 20; height: auto;
    display: grid; grid-template-columns: 1fr auto; grid-template-areas: 'brand foot' 'nav nav';
    align-items: center; gap: 6px 12px; padding: 10px 16px 0;
    border-right: none; border-bottom: 1px solid var(--border);
  }
  .brand-wrap { grid-area: brand; display: flex; align-items: baseline; gap: 8px; }
  .brand { font-size: 20px; }
  .tagline, .status { display: none; }
  .foot { grid-area: foot; margin: 0; flex-direction: row; align-items: center; gap: 4px; }
  .foot-link { margin: 0; padding: 3px 7px; white-space: nowrap; }
  nav {
    grid-area: nav; flex-direction: row; margin: 0; gap: 18px;
    overflow-x: auto; overflow-y: hidden; scrollbar-width: none; padding-bottom: 8px;
  }
  nav a { font-size: 15px; white-space: nowrap; padding: 4px 0; }
  .glide { left: 0; top: auto; bottom: 0; width: var(--gw); height: 2px; margin: 0; border-radius: 1px; transform: translateX(var(--gx)); }
  .glide.anim { transition: transform 0.36s var(--ease-glide), width 0.36s var(--ease-glide), opacity 0.2s; }
}
</style>

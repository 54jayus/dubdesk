import { createRouter, createWebHashHistory } from 'vue-router'
import { api } from './api/client'

// 使用 hash 路由：服务端只需托管静态文件，无需回退配置
export const router = createRouter({
  history: createWebHashHistory(),
  routes: [
    { path: '/', redirect: '/groups' },
    { path: '/login', name: 'login', component: () => import('./pages/LoginPage.vue') },
    { path: '/groups', name: 'groups', component: () => import('./pages/GroupsPage.vue') },
    { path: '/groups/:id', name: 'group', component: () => import('./pages/GroupWorkspace.vue'), props: (r) => ({ id: Number(r.params.id) }) },
    { path: '/projects', name: 'projects', component: () => import('./pages/ProjectsPage.vue') },
    { path: '/projects/:id', name: 'project', component: () => import('./pages/ProjectEditor.vue'), props: (r) => ({ id: Number(r.params.id) }) },
    { path: '/voices', name: 'voices', component: () => import('./pages/VoicesPage.vue') },
    { path: '/dictionary', name: 'dictionary', component: () => import('./pages/DictionaryPage.vue') },
    { path: '/settings', name: 'settings', component: () => import('./pages/SettingsPage.vue') },
    { path: '/system', name: 'system', component: () => import('./pages/SystemPage.vue') },
    { path: '/architecture', name: 'architecture', component: () => import('./pages/ArchitecturePage.vue') },
  ],
})

export function safeNextPath(raw: unknown): string {
  if (typeof raw !== 'string') return '/groups'
  if (!raw.startsWith('/') || raw.startsWith('//') || raw.startsWith('/login')) return '/groups'
  return raw
}

let checked = false
router.beforeEach(async (to) => {
  if (to.name === 'login') {
    try {
      const s = await api.authStatus()
      if (s.authenticated) {
        checked = true
        return safeNextPath(to.query.next)
      }
    } catch {
      /* 服务端不可达时留在登录页 */
    }
    return true
  }
  if (checked) return true
  try {
    const s = await api.authStatus()
    if (!s.authenticated) return { name: 'login', query: { next: to.fullPath } }
    checked = true
  } catch {
    /* 服务端不可达时照常进入，由页面显示错误 */
  }
  return true
})

export function resetAuthCheck() {
  checked = false
}

/** 首屏显示后，空闲时把其他页面的代码先下载好：第一次切换页面时不再等下载、闪一下空白 */
export function prefetchPages() {
  const run = () => {
    for (const r of router.getRoutes()) {
      const c = r.components?.default
      if (typeof c === 'function') void (c as () => Promise<unknown>)().catch(() => {})
    }
  }
  const idle = (window as Window & { requestIdleCallback?: (cb: () => void) => void }).requestIdleCallback
  router.isReady().then(() => (idle ? idle(run) : setTimeout(run, 1500)))
}

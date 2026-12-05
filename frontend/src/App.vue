<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, type Health, type SystemStatus } from './api/client'
import { resetAuthCheck } from './router'

const route = useRoute()
const router = useRouter()
const health = ref<Health | null>(null)
const offline = ref(false)
const status = ref<SystemStatus | null>(null)

const errorCount = computed(() => status.value?.alerts.filter((a) => a.level === 'error').length ?? 0)
const alertCount = computed(() => status.value?.alerts.length ?? 0)
const defaultEngine = computed(() => status.value?.engines.find((e) => e.is_default) ?? null)

async function loadHealth() {
  try {
    health.value = await api.health()
    offline.value = false
  } catch {
    offline.value = true
    return
  }
  if (route.name === 'login') return
  try {
    status.value = await api.system.status()
  } catch {
    /* 未登录时忽略 */
  }
}

async function logout() {
  await api.logout()
  resetAuthCheck()
  router.push({ name: 'login' })
}

// 换页面时刷新一次，例如在「系统」页备份后，顶栏提醒立即更新
watch(() => route.fullPath, loadHealth)

onMounted(() => {
  loadHealth()
  setInterval(loadHealth, 30_000)
})
</script>

<template>
  <header v-if="route.name !== 'login'" class="topbar">
    <div class="topbar-inner">
      <router-link to="/projects" class="brand">DubDesk</router-link>
      <nav>
        <router-link to="/projects">文稿</router-link>
        <router-link to="/voices">音色</router-link>
        <router-link to="/dictionary">发音词典</router-link>
        <router-link to="/system">系统</router-link>
      </nav>
      <div class="spacer" />
      <div class="status small">
        <span v-if="offline" class="badge failed">服务端未连接</span>
        <template v-else-if="health">
          <span class="badge" :class="health.llm_configured ? 'done' : ''">LLM {{ health.llm_configured ? '已配置' : '未配置' }}</span>
          <span class="badge" :class="defaultEngine?.loaded ? 'done' : ''"
            :title="defaultEngine?.loaded ? '模型已在显存中' : '模型未加载：下次生成时自动加载，需要等 1–4 分钟'">
            引擎 {{ health.default_engine }}{{ defaultEngine ? (defaultEngine.loaded ? ' · 已加载' : ' · 未加载') : '' }}
          </span>
          <router-link v-if="alertCount" to="/system" class="badge" :class="errorCount ? 'failed' : 'warning'"
            :title="status!.alerts.map((a) => a.message).join('；')">
            {{ alertCount }} 条提醒
          </router-link>
          <span v-if="!health.ffmpeg" class="badge failed">缺少 ffmpeg</span>
        </template>
      </div>
      <button v-if="health?.auth_required" class="btn small" @click="logout">退出</button>
    </div>
  </header>
  <router-view />
</template>

<style scoped>
.topbar { background: var(--surface); border-bottom: 1px solid var(--border); position: sticky; top: 0; z-index: 10; }
.topbar-inner { max-width: 1120px; margin: 0 auto; padding: 0 24px; height: 52px; display: flex; align-items: center; gap: 24px; }
.brand { font-weight: 700; color: var(--text); }
nav { display: flex; gap: 4px; }
nav a { color: var(--muted); padding: 6px 10px; border-radius: 6px; }
nav a.router-link-active { color: var(--accent); background: var(--accent-soft); }
.status { display: flex; gap: 6px; }
</style>

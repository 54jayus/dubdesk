<script setup lang="ts">
import { ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorMessage } from '../api/client'
import { resetAuthCheck } from '../router'

const route = useRoute()
const router = useRouter()
const token = ref('')
const error = ref('')
const busy = ref(false)

async function submit() {
  busy.value = true
  error.value = ''
  try {
    await api.login(token.value)
    resetAuthCheck()
    router.replace(typeof route.query.next === 'string' ? route.query.next : '/projects')
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="wrap">
    <form class="card login" @submit.prevent="submit">
      <h1>DubDesk</h1>
      <p class="muted">AI 配音工作台</p>
      <hr />
      <label class="field">
        访问口令
        <input v-model="token" type="password" autocomplete="current-password" autofocus />
      </label>
      <div v-if="error" class="error">{{ error }}</div>
      <button class="btn primary" :disabled="busy || !token">登录</button>
    </form>
  </div>
</template>

<style scoped>
.wrap { min-height: 100vh; display: grid; place-items: center; }
.login { width: 360px; max-width: calc(100vw - 32px); padding: 36px 32px 32px; display: flex; flex-direction: column; gap: 14px; }
.login p { margin: -8px 0 4px; }
.login .btn { justify-content: center; }
</style>

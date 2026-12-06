<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { api, errorMessage } from '../api/client'
import { resetAuthCheck, safeNextPath } from '../router'

const route = useRoute()
const router = useRouter()
const token = ref('')
const showToken = ref(false)
const error = ref('')
const busy = ref(false)
const inputEl = ref<HTMLInputElement | null>(null)

async function submit() {
  if (!token.value) return
  busy.value = true
  error.value = ''
  try {
    await api.login(token.value)
    resetAuthCheck()
    router.replace(safeNextPath(route.query.next))
  } catch (e) {
    error.value = errorMessage(e)
  } finally {
    busy.value = false
  }
}

onMounted(() => {
  inputEl.value?.focus()
})
</script>

<template>
  <div class="wrap">
    <form class="card login" @submit.prevent="submit">
      <h1>DubDesk</h1>
      <p class="muted">AI 配音工作台</p>
      <hr />
      <label class="field">
        访问口令
        <div class="pw-box">
          <input
            ref="inputEl"
            v-model="token"
            :type="showToken ? 'text' : 'password'"
            placeholder="请输入访问口令"
            autocomplete="current-password"
          />
          <button type="button" class="btn small ghost toggle" :aria-label="showToken ? '隐藏口令' : '显示口令'" @click="showToken = !showToken">
            {{ showToken ? '隐藏' : '显示' }}
          </button>
        </div>
      </label>
      <div v-if="error" class="error">{{ error }}</div>
      <button class="btn primary" :disabled="busy || !token">{{ busy ? '登录中…' : '登录' }}</button>
    </form>
  </div>
</template>

<style scoped>
.wrap { min-height: 100vh; display: grid; place-items: center; padding: 16px; }
.login { width: 360px; max-width: 100%; padding: 36px 32px 32px; display: flex; flex-direction: column; gap: 14px; }
.login p { margin: -8px 0 4px; }
.pw-box { position: relative; display: flex; align-items: center; }
.pw-box input { width: 100%; padding-right: 56px; }
.pw-box .toggle { position: absolute; right: 4px; font-size: 12px; color: var(--muted); }
.login .btn.primary { justify-content: center; height: 38px; }
</style>

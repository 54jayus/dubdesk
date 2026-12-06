import { createApp } from 'vue'
import App from './App.vue'
import { prefetchPages, resetAuthCheck, router } from './router'
import { setUnauthorizedHandler } from './api/client'
import './styles/main.css'

setUnauthorizedHandler(() => {
  resetAuthCheck()
  if (router.currentRoute.value.name !== 'login') {
    router.push({ name: 'login', query: { next: router.currentRoute.value.fullPath } })
  }
})

createApp(App).use(router).mount('#app')
prefetchPages()

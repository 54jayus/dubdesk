import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发模式：Vite 开发服务器把 /api 代理到服务端。
// 服务端不在本机时，用环境变量 VITE_API_TARGET 指定，例如 http://192.168.1.100:8000
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const target = env.VITE_API_TARGET || 'http://127.0.0.1:8000'
  return {
    plugins: [vue()],
    server: {
      host: true,
      port: 5173,
      proxy: { '/api': { target, changeOrigin: true } },
    },
  }
})

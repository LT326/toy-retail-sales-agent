import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发期把 /api 代理到本地后端；生产由 nginx 反代（见 nginx.conf）
export default defineConfig({
  plugins: [vue()],
  resolve: {
    // 用 '/src' 而不是 node:url，避免给配置文件引入 @types/node 依赖
    alias: {
      '@': '/src',
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
      '/health': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
})

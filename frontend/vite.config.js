import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

// 开发期把 /api 转发到本地后端，前端不需要写后端域名
// 后端开发服务默认监听 8000；如需其他端口可通过 GEOAGENT_API_PROXY_TARGET 覆盖。
const apiProxyTarget = process.env.GEOAGENT_API_PROXY_TARGET || 'http://127.0.0.1:8000'

export default defineConfig({
  plugins: [vue()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: apiProxyTarget,   // 不用 localhost：Windows 上可能解析成 IPv6 ::1，而 uvicorn 绑的是 IPv4
        changeOrigin: true,
      },
      '/uploads': {
        // 聊天图片/附件落盘后的静态文件（历史回看 <img src="/uploads/chat/xx.jpg">）
        target: apiProxyTarget,
        changeOrigin: true,
      },
    },
  },
})

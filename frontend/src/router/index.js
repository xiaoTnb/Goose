import { createRouter, createWebHistory } from 'vue-router'

// 归属：M4 管理线。示例路由让你一跑就通；页面文件各自建。
const routes = [
  { path: '/', component: () => import('../views/chat.vue') },      // 问答线
  { path: '/login', component: () => import('../views/login.vue') }, // 管理线
]

export default createRouter({
  history: createWebHistory(),
  routes,
})
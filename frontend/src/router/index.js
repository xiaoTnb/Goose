import { createRouter, createWebHistory } from 'vue-router'

// 登录做弹窗（chat.vue 内 LoginModal），不做独立跳转页。
const routes = [
  { path: '/', component: () => import('../views/chat.vue') },      // 问答线（含知识库/看板视图切换）
  { path: '/:pathMatch(.*)*', redirect: '/' },                      // 手输未知路径回首页，不再白屏
]

export default createRouter({
  history: createWebHistory(),
  routes,
})

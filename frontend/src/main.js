import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import 'element-plus/dist/index.css'
import './styles/tokens.css'   // 设计令牌 + 全局基底（色板唯一出处）
import './styles/layout.css'   // 应用壳层、页面滚动容器与响应式间距
import './styles/admin.css'   // 管理页共享控件（ghost-btn / op）
import App from './App.vue'
import router from './router/index.js'

const app = createApp(App)
app.use(createPinia())
app.use(router)
app.use(ElementPlus)
app.mount('#app')

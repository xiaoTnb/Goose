// 登录态 — M6 认证（chat.vue 与 LoginModal 共享的模块级单例）。
// 免登录对话：问答不需要账号；登录解锁数据看板，admin 额外解锁知识库/用户管理。
import { reactive } from 'vue'
import { get, post, put, getToken, setToken, clearToken } from './rest.js'

const USER_KEY = 'geo_user'

export const authState = reactive({
  // 刷新后先信本地缓存（避免界面闪动），onMounted 再异步 /me 校验真伪
  user: JSON.parse(localStorage.getItem(USER_KEY) || 'null'),
  checked: false,   // /me 校验是否完成
})

export const isAdmin = () => authState.user?.role === 'admin'

function saveUser(user) {
  authState.user = user
  localStorage.setItem(USER_KEY, JSON.stringify(user))
}

export async function login(username, password) {
  const r = await post('/api/auth/login', { username, password })
  setToken(r.token)
  saveUser(r.user)
  return r.user
}

export async function register(username, password) {
  const r = await post('/api/auth/register', { username, password })
  setToken(r.token)
  saveUser(r.user)   // 注册即登录
  return r.user
}

// 本人凭旧密码改新密码（改完旧票仍在有效期内，属已知取舍）
export async function changePassword(oldPassword, newPassword) {
  await post('/api/auth/change-password', { old_password: oldPassword, new_password: newPassword })
}

// ---- 用户管理（admin）----

export async function fetchUsers() {
  const r = await get('/api/auth/users')
  return r.users || []
}

export async function setUserRole(userId, role) {
  await put(`/api/auth/users/${userId}/role`, { role })
}

// 启用 / 禁用账号（禁用立即生效：登录与已发出的票都会被拦）
export async function setUserStatus(userId, isActive) {
  await put(`/api/auth/users/${userId}/status`, { is_active: isActive })
}

export async function resetUserPassword(userId, newPassword) {
  await put(`/api/auth/users/${userId}/password`, { new_password: newPassword })
}

export function logout() {
  clearToken()
  authState.user = null
  localStorage.removeItem(USER_KEY)
}

// 页面刷新后校验本地存的票还有没有效（无效则清空登录态）
export async function checkMe() {
  if (!getToken()) {
    authState.user = null
    authState.checked = true
    return
  }
  try {
    const r = await get('/api/auth/me')
    saveUser(r.user)
  } catch {
    authState.user = null
    localStorage.removeItem(USER_KEY)
  }
  authState.checked = true
}

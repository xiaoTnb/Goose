// REST 调用封装 — M6 管理线（登录 / 文档 / 统计共用）。
// 统一带 JWT（localStorage）；401 = 票失效，清票并弹统一提示，界面据此引导重新登录。
import { ElMessage } from 'element-plus'

const TOKEN_KEY = 'geo_token'

export const getToken = () => localStorage.getItem(TOKEN_KEY) || ''
export const setToken = (t) => localStorage.setItem(TOKEN_KEY, t)
export const clearToken = () => localStorage.removeItem(TOKEN_KEY)

// 401 提示节流：并发请求同时票失效时只弹一次，避免提示轰炸
let _last401Toast = 0

async function request(method, url, body = null, isForm = false) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body && !isForm) headers['Content-Type'] = 'application/json'
  const res = await fetch(url, {
    method,
    headers,
    body: body ? (isForm ? body : JSON.stringify(body)) : null,
  })
  if (res.status === 401) {
    clearToken()   // 票失效/未登录：先清掉，调用方根据登录态引导重新登录
    // 登录接口本身的 401 不在此提示（LoginModal 已有表单内错误展示）
    if (!url.includes('/api/auth/login') && Date.now() - _last401Toast > 3000) {
      _last401Toast = Date.now()
      ElMessage.warning('登录已过期，请重新登录')
    }
    throw new Error('登录已过期，请重新登录')
  }
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `请求失败: ${res.status}`)
  }
  return res.json()
}

export const get = (url) => request('GET', url)
export const post = (url, body) => request('POST', url, body)
export const put = (url, body) => request('PUT', url, body)
export const del = (url) => request('DELETE', url)
// 文档上传走 multipart（FormData 交给 fetch 自动设 Content-Type）
export const postForm = (url, form) => request('POST', url, form, true)

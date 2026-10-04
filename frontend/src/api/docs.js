// 知识库文档接口 — M8（上传≠入库 · 双开关）。
// 权限：policy / upload / status / ingest / searchable / preview / remove 走 admin；
//       submit / mine / withdraw 任意登录用户可用。
import { get, post, put, del, postForm } from './rest.js'

// ---- 列表与域级策略 ----
export const fetchDocs = (domain, status = '') =>
  get(`/api/documents?domain=${domain}&status=${status}`)

export const fetchPolicy = (domain) => get(`/api/documents/policy?domain=${domain}`)
export const savePolicy = (domain, needReview) =>
  put('/api/documents/policy', { domain, need_review: needReview })

// ---- 上传 / 投稿 ----
export const uploadDoc = (form) => postForm('/api/documents/upload', form)
export const submitDoc = (form) => postForm('/api/documents/submit', form)
export const fetchMyDocs = () => get('/api/documents/mine')
export const withdrawDoc = (id) => post(`/api/documents/${id}/withdraw`)

// ---- 审核 / 入库 / 检索开关 ----
export const reviewDoc = (id, status) => put(`/api/documents/${id}/status`, { status })
export const ingestDoc = (id) => post(`/api/documents/${id}/ingest`)
export const ingestCachedDoc = (id) => post(`/api/documents/${id}/ingest-cached`)
export const fetchIngestStage = (id) => get(`/api/documents/${id}/ingest-stage`)
export const setDocSearchable = (id, searchable) =>
  put(`/api/documents/${id}/searchable`, { searchable })

// ---- 预览 / 删除 ----
export const previewDoc = (id) => get(`/api/documents/${id}/preview`)
export const removeDoc = (id) => del(`/api/documents/${id}`)

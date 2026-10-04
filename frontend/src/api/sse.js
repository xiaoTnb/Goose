// SSE 流式封装 — 归属：M5 问答线。
// fetch + POST + ReadableStream 解析 SSE（替代 EventSource GET）：
//   - 不受 URL 长度限制（长问题 / 图片 base64 放请求体）
//   - 事件契约同 CONTRACT §3.3：retrieve / judge / rewrite / clarify / token / done / error
// 会话历史、附件上传、消息回滚走普通 fetch。
// 会话隔离（M6 隐私）：所有请求尽量带 JWT——后端据此把消息记到 user_id 名下、
// 校验会话归属；未登录也能用（匿名），隔离靠前端本地 ids 名单。
import { getToken } from './rest.js'

const authHeaders = () => {
  const token = getToken()
  return token ? { Authorization: `Bearer ${token}` } : {}
}

function parseSseFrame(frame) {
  let event = 'message'
  let data = ''
  for (const line of frame.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data += line.slice(5).trim()
  }
  try {
    return { event, data: JSON.parse(data) }
  } catch (error) {
    console.error(`${event} 事件数据解析失败:`, error)
    return null
  }
}

export function streamChat(payload = {}, handlers = {}) {
  const controller = new AbortController()
  const decoder = new TextDecoder()
  let buffer = ''

  ;(async () => {
    try {
      const res = await fetch('/api/chat/stream', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', ...authHeaders() },
        body: JSON.stringify(payload),
        signal: controller.signal,
      })
      if (!res.ok) {
        let detail = `问答请求失败（${res.status}）`
        try {
          const body = await res.json()
          let d = body?.detail
          if (Array.isArray(d)) {   // pydantic 422：[{msg: 'Value error, ...'}] 拼成人话
            d = d.map((e) => (e?.msg || '').replace(/^Value error,\s*/, '')).filter(Boolean).join('；')
          }
          if (typeof d === 'string' && d) detail = d
        } catch { /* 非 JSON 错误体，退回状态码提示 */ }
        handlers.onError?.(new Error(detail))
        return
      }
      const reader = res.body.getReader()
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        let idx
        while ((idx = buffer.indexOf('\n\n')) >= 0) {
          const frame = buffer.slice(0, idx)
          buffer = buffer.slice(idx + 2)
          const ev = parseSseFrame(frame)
          if (ev && handlers[ev.event]) handlers[ev.event](ev.data)
        }
      }
      // 流结束但从未收到 done/error（代理断线、后端崩）：给调用方收尾机会
      handlers.onEnd?.()
    } catch (error) {
      if (error?.name !== 'AbortError') handlers.onError?.(error)
      // AbortError = 用户点「停止」主动断开，调用方已就地收尾，不再报误差
    }
  })()

  return { close: () => controller.abort() }
}

export async function fetchHistory(sessionId = 'demo-session', limit = 50) {
  const res = await fetch(`/api/chat/history?session_id=${encodeURIComponent(sessionId)}&limit=${limit}`, {
    headers: authHeaders(),
  })
  if (!res.ok) {
    throw new Error(`拉取会话历史失败: ${res.status}`)
  }
  const data = await res.json()
  return data.messages || []
}

// 会话列表：登录态由后端按 user_id 过滤；未登录传本地 ids 名单（?ids=）只看自己的
export async function fetchSessions(localIds = []) {
  const qs = localIds.length ? `?ids=${encodeURIComponent(localIds.join(','))}` : ''
  const res = await fetch(`/api/history/sessions${qs}`, { headers: authHeaders() })
  if (!res.ok) {
    throw new Error(`拉取会话列表失败: ${res.status}`)
  }
  const data = await res.json()
  return data.sessions || []
}

// 登录瞬间认领：把本浏览器匿名时期创建的会话划归自己名下（幂等）
export async function claimSessions(sessionIds = []) {
  const res = await fetch('/api/history/claim', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ session_ids: sessionIds }),
  })
  if (!res.ok) {
    throw new Error(`会话认领失败: ${res.status}`)
  }
  return res.json()
}

// 聊天附件 → 解析文本（md/txt/docx/pdf；扫描 PDF 自动 OCR，大文件稍慢）
export async function uploadAttachment(file) {
  const form = new FormData()
  form.append('file', file)
  // 必须带登录票：后端 /attachments 用 get_current_user（强制登录），
  // 漏了 Authorization 一律 401「未登录」，前端只能看到一句"解析失败"，
  // 附件因此永远发不出去。注意 FormData 不要手动设 Content-Type（boundary 由浏览器补）。
  const res = await fetch('/api/chat/attachments', {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `附件解析失败: ${res.status}`)
  }
  return res.json()
}

export async function uploadVideo(file) {
  const form = new FormData()
  form.append('file', file)
  const res = await fetch('/api/chat/videos', {
    method: 'POST',
    headers: authHeaders(),
    body: form,
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `视频上传失败: ${res.status}`)
  }
  return res.json()
}

// 会话回滚：删除 after_id 之后的所有消息（前端"重新生成"用）
export async function deleteMessages(sessionId, afterId = 0) {
  const res = await fetch(
    `/api/chat/messages?session_id=${encodeURIComponent(sessionId)}&after_id=${afterId}`,
    { method: 'DELETE', headers: authHeaders() },
  )
  if (!res.ok) {
    throw new Error(`消息回滚失败: ${res.status}`)
  }
  return res.json()
}

// 会话重命名：标题存 session_metas，不落在 messages 上
export async function renameSession(sessionId, title) {
  const res = await fetch(`/api/history/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ title }),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `重命名失败: ${res.status}`)
  }
  return res.json()
}

// 整会话删除（消息 + 自定义标题 + 反馈一起清），区别于 deleteMessages 的回滚
export async function deleteSession(sessionId) {
  const res = await fetch(`/api/history/sessions/${encodeURIComponent(sessionId)}`, {
    method: 'DELETE',
    headers: authHeaders(),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `删除会话失败: ${res.status}`)
  }
  return res.json()
}

// 回答反馈 👍/👎：同一人对同一条消息只保留一条，改主意即覆盖
export async function sendFeedback({ messageId, sessionId = '', rating, comment = '' }) {
  const res = await fetch('/api/history/feedback', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', ...authHeaders() },
    body: JSON.stringify({ message_id: messageId, session_id: sessionId, rating, comment }),
  })
  if (!res.ok) {
    const detail = await res.json().catch(() => ({}))
    throw new Error(detail.detail || `反馈提交失败: ${res.status}`)
  }
  return res.json()
}

<template>
  <AppShell v-model:sidebar-open="sidebarOpen" menu-label="打开侧栏导航">
    <template #sidebar>
      <aside class="side-bar">
        <button class="new-session-btn" @click="createSession">＋ 新会话</button>

        <!-- 历史会话：点条目切换会话；悬停出现重命名/删除 -->
        <div class="session-block">
          <div class="session-head">
            <span>历史会话</span>
            <span v-if="sessions.length" class="session-count">{{ filteredSessions.length }}</span>
          </div>
          <el-input
            v-if="sessions.length > 4"
            v-model="sessionQuery"
            class="session-search"
            size="small"
            clearable
            placeholder="搜索会话标题"
          />
          <div class="session-list">
            <div
              v-for="s in filteredSessions"
              :key="s.session_id"
              class="session-item"
              :class="{ active: s.session_id === sessionId && view === 'chat' }"
              role="button"
              tabindex="0"
              @click="switchSession(s.session_id)"
              @keydown.enter="switchSession(s.session_id)"
              :title="s.title"
            >
              <span class="session-title">{{ s.title }}</span>
              <span class="session-meta">{{ s.msg_count }} 条</span>
              <span class="session-acts">
                <span class="session-act" title="重命名" @click.stop="onRename(s)">✎</span>
                <span class="session-act danger" title="删除" @click.stop="onDelete(s)">✕</span>
              </span>
            </div>
            <p v-if="!sessions.length" class="session-empty">还没有会话，点上方新建</p>
            <p v-else-if="!filteredSessions.length" class="session-empty">没有匹配「{{ sessionQuery }}」的会话</p>
          </div>
        </div>

        <!-- 系统功能区（投稿登录即可用；数据看板/知识库/用户管理/模型设置 admin 专属） -->
        <nav class="side-nav">
          <div
            v-if="authState.user" class="nav-item" :class="{ active: view === 'submit' }"
            role="button" tabindex="0"
            @click="goView('submit')" @keydown.enter="goView('submit')"
          >
            <el-icon><Upload /></el-icon><span>资料投稿</span>
          </div>
          <div
            v-if="isAdmin()" class="nav-item" :class="{ active: view === 'stats' }"
            role="button" tabindex="0"
            @click="goView('stats')" @keydown.enter="goView('stats')"
          >
            <el-icon><DataAnalysis /></el-icon><span>数据看板</span>
          </div>
          <div
            v-if="isAdmin()" class="nav-item" :class="{ active: view === 'docs' }"
            role="button" tabindex="0"
            @click="goView('docs')" @keydown.enter="goView('docs')"
          >
            <el-icon><Collection /></el-icon><span>知识库</span>
          </div>
          <div
            v-if="isAdmin()" class="nav-item" :class="{ active: view === 'users' }"
            role="button" tabindex="0"
            @click="goView('users')" @keydown.enter="goView('users')"
          >
            <el-icon><User /></el-icon><span>用户管理</span>
          </div>
          <div
            v-if="isAdmin()" class="nav-item" :class="{ active: view === 'models' }"
            role="button" tabindex="0"
            @click="goView('models')" @keydown.enter="goView('models')"
          >
            <el-icon><Cpu /></el-icon><span>模型设置</span>
          </div>
        </nav>

        <!-- 底部：个人区 -->
        <div class="side-foot">
          <div v-if="authState.user" class="user-chip">
            <span class="user-avatar">{{ authState.user.username.slice(0, 1).toUpperCase() }}</span>
            <span class="user-name">{{ authState.user.username }}</span>
            <span v-if="authState.user.role === 'admin'" class="role-badge">管理员</span>
          </div>
          <div v-if="authState.user" class="foot-actions">
            <span class="foot-link" @click="openPassword">修改密码</span>
            <span class="foot-link danger" @click="logout">退出登录</span>
          </div>
          <button v-else class="login-btn" @click="openLogin">
            <el-icon><Lock /></el-icon><span>登录</span>
          </button>
        </div>
      </aside>
    </template>
    <!-- 主内容区视图切换：对话 / 知识库管理 / 数据看板（豆包式单页三视图） -->
    <section class="main-col">
      <template v-if="view === 'chat'">
      <header class="chat-header">
        <h1>geoAgent 问答</h1>
      </header>

      <div class="message-list" ref="msgList">
        <div v-if="messages.length === 0" class="welcome">
          <div class="welcome-logo">geoAgent</div>
          <div class="welcome-title">有什么可以帮你的？</div>
          <div class="welcome-sub">基于校园知识库的智能问答，支持文字、图片、文件提问</div>
          <div v-if="authState.user" class="welcome-asks">
            <span
              v-for="(q, qi) in SUGGESTED"
              :key="qi"
              class="welcome-ask"
              @click="askSuggested(q)"
            >{{ q }}</span>
          </div>
          <button v-if="!authState.user" class="welcome-login" @click="openLogin">登录后开始使用</button>
        </div>
        <div
          v-for="(message, index) in messages"
          :key="index"
          :class="['message-row', message.role]"
        >
          <div class="avatar">{{ message.role === 'user' ? '我' : 'AI' }}</div>
          <div class="bubble-wrap">
            <!-- 思考面板：头部状态条常驻，点击切换展开；展开态为时间线步骤流 -->
            <div
              v-if="message.role === 'assistant' && message.thinking && message.thinking.length"
              class="thinking-block"
            >
              <div class="thinking-header" @click="toggleThinking(message)">
                <span class="status-dot" :class="{ active: !message.done }"></span>
                <span class="thinking-status">{{ message.done ? '已深度思考' : '正在思考' }}</span>
                <span class="thinking-count">{{ message.thinking.length }} 个步骤</span>
                <span v-if="message.webUsed" class="thinking-web-tag">含联网搜索</span>
                <span class="thinking-arrow" :class="{ open: !message.thinkingCollapsed }">▾</span>
              </div>
              <div v-if="!message.thinkingCollapsed" class="thinking-lines">
                <div
                  v-for="(t, ti) in message.thinking"
                  :key="ti"
                  class="thinking-line"
                  :class="{ pending: t.pending }"
                >
                  <span class="thinking-step" :class="stepClass(t.label)">{{ t.label }}</span>
                  <span class="thinking-detail">{{ t.detail }}</span>
                </div>
              </div>
            </div>

            <!-- 联网兜底提示：知识库没命中、答案来自网络时必须显式告知，不能只藏在来源列表里 -->
            <div
              v-if="message.role === 'assistant' && message.webUsed && !message.clarify"
              class="web-notice"
            >
              <span class="web-notice-icon">!</span>
              <div>
                <strong>知识库中没有相关资料。</strong>
                以下内容来自<strong>网络搜索</strong>，不是本站知识库的结论，请谨慎辨别并注意核实。
              </div>
            </div>

            <!-- 主回答 / 用户消息（用户消息可带图片与附件） -->
            <div v-if="message.role === 'user'" class="bubble">
              <el-image
                v-for="(src, ii) in message.images || []"
                :key="ii"
                :src="src"
                :preview-src-list="message.images"
                :initial-index="ii"
                fit="cover"
                preview-teleported
                class="user-img"
              />
              <video
                v-for="(video, vi) in message.videos || []"
                :key="`video-${vi}`"
                :src="video.url"
                controls
                class="user-video"
              ></video>
              <div v-if="message.content">{{ message.content }}</div>
              <div v-if="message.attachments && message.attachments.length" class="user-atts">
                附件：{{ message.attachments.map((a) => a.filename).join('、') }}
              </div>
            </div>
            <div v-if="message.role === 'user'" class="msg-actions user-actions">
              <span class="act-btn" @click="editMessage(index)">✎ 编辑并重发</span>
            </div>
            <!-- 流式期间出纯文本（半截 markdown 渲染出来是碎片），done 后再渲染 -->
            <div v-if="message.role !== 'user'" class="bubble" :class="{ clarify: message.clarify, 'msg-error': message.error }">
              <div
                v-if="message.done && message.content"
                class="md"
                v-html="renderMd(message.content)"
              ></div>
              <template v-else>{{ message.content || (message.pending ? '正在思考…' : '') }}</template>
            </div>

            <!-- 生成后自评不达标：提示这是个"部分回答"，遗漏点列出来，不假装完整 -->
            <div
              v-if="message.selfcheck && message.selfcheck.supported === false"
              class="selfcheck-box"
            >
              <div class="selfcheck-title">
                <span class="selfcheck-icon">!</span>
                这条回答可能不完整
              </div>
              <div class="selfcheck-detail">
                自评发现回答未完全被知识库资料支持<span
                  v-if="message.selfcheck.confidence !== undefined && message.selfcheck.confidence !== null"
                >（置信度 {{ Number(message.selfcheck.confidence).toFixed(2) }}）</span>。
                <template v-if="message.selfcheck.missing && message.selfcheck.missing.length">
                  可能遗漏：{{ message.selfcheck.missing.join('；') }}。
                </template>
                <template v-if="message.selfcheck.note">{{ message.selfcheck.note }}</template>
                建议补充更具体的描述，或向相关专业老师确认。
              </div>
            </div>

            <!-- clarify 反问附带的知识库线索：反问也不空手，用户能先看到最接近的资料 -->
            <div v-if="message.clarify && message.related && message.related.length" class="related-box">
              <div class="related-title">知识库中最接近的内容</div>
              <div v-for="(r, ri) in message.related" :key="ri" class="related-item">
                <strong v-if="r.title">{{ r.title }}</strong>
                <pre class="related-text">{{ r.text }}</pre>
              </div>
            </div>

            <!-- 来源引用 -->
            <div v-if="message.sources && message.sources.length" class="sources-box">
              <div class="sources-title" @click="toggleSources(message)">
                <span>{{ message.showSources ? '收起来源' : `查看来源（${message.sources.length}）` }}</span>
                <span class="panel-chevron">{{ message.showSources ? '−' : '+' }}</span>
              </div>
              <div v-if="message.showSources" class="sources-list">
                <div v-for="(s, si) in message.sources" :key="si" class="source-item">
                  <div class="source-head">
                    <a
                      v-if="isHttp(s.url)"
                      class="source-link"
                      :href="s.url"
                      target="_blank"
                      rel="noopener noreferrer"
                    >{{ s.title || s.url }}</a>
                    <strong v-else>{{ s.title || '（无标题）' }}</strong>
                    <span v-if="s.origin === 'web'" class="web-tag">网络</span>
                    <small>{{ s.source }} · {{ Number(s.score).toFixed(2) }}</small>
                  </div>
                  <pre v-if="s.text" class="source-text">{{ s.text }}</pre>
                </div>
              </div>
            </div>

            <!-- 操作条：复制 / 重新生成 / 反馈 / 耗时 -->
            <div
              v-if="message.role === 'assistant' && message.done && !message.clarify"
              class="msg-actions"
            >
              <span v-if="message.content" class="act-btn" @click="copyAnswer(message)">⧉ 复制</span>
              <span v-if="message.id" class="act-btn" @click="regenerate(index)">↻ 重新生成</span>
              <template v-if="message.id">
                <span class="act-sep"></span>
                <span
                  class="act-btn"
                  :class="{ on: message.feedback === 'up' }"
                  title="这个回答有帮助"
                  @click="rate(message, 'up')"
                >👍 有帮助</span>
                <span
                  class="act-btn"
                  :class="{ on: message.feedback === 'down' }"
                  title="这个回答没帮到我"
                  @click="rate(message, 'down')"
                >👎 没帮助</span>
              </template>
              <span v-if="message.elapsedMs" class="act-time">
                {{ (message.elapsedMs / 1000).toFixed(1) }}s
              </span>
            </div>

            <!-- 失败重试：复用 regenerate（它会跳过没落库的失败轮，幂等） -->
            <div
              v-if="message.role === 'assistant' && message.error"
              class="msg-actions"
            >
              <span class="act-btn danger" @click="regenerate(index)">↻ 重试这次提问</span>
            </div>
          </div>
        </div>
      </div>

      <footer class="composer">
        <!-- 待发送的图片/附件预览条 -->
        <div v-if="pendingImages.length || pendingVideos.length || pendingFiles.length" class="pending-chips">
          <span v-for="(img, i) in pendingImages" :key="'img' + i" class="chip">
            <img :src="img.dataUrl" class="chip-thumb" />
            <span class="chip-name">{{ img.name }}</span>
            <span class="chip-x" @click="removeImage(i)">×</span>
          </span>
          <span v-for="(video, i) in pendingVideos" :key="'video' + i" class="chip">
            <span class="chip-name"><el-icon><VideoPause /></el-icon>{{ video.filename }}</span>
            <span v-if="video.loading" class="chip-loading">上传中…</span>
            <span v-else-if="video.error" class="chip-error" :title="video.error">上传失败</span>
            <span class="chip-x" @click="removeVideo(i)">×</span>
          </span>
          <span v-for="(f, i) in pendingFiles" :key="'file' + i" class="chip">
            <span class="chip-name"><el-icon><Document /></el-icon>{{ f.filename }}</span>
            <span v-if="f.loading" class="chip-loading">解析中…</span>
            <span v-else-if="f.error" class="chip-error" :title="f.error">解析失败</span>
            <span class="chip-x" @click="removeFile(i)">×</span>
          </span>
        </div>

        <div class="input-row">
          <div class="tool-btns">
            <button class="tool-btn" title="附图片提问（AI 看图后检索回答）" @click="imageInput?.click()">
              <el-icon><Picture /></el-icon>
            </button>
            <button class="tool-btn" title="附视频提问（AI 分析画面和声音）" @click="videoInput?.click()">
              <el-icon><VideoPause /></el-icon>
            </button>
            <button class="tool-btn" title="附文件提问（md / txt / docx / pdf）" @click="docInput?.click()">
              <el-icon><Paperclip /></el-icon>
            </button>
          </div>
          <el-input
            ref="composerInput"
            v-model="draft"
            type="textarea"
            :rows="2"
            resize="none"
            :placeholder="authState.user ? '请输入你的问题，可附带图片或文件（支持 Ctrl+V 粘贴图片）…' : '请先登录后开始提问'"
            @keydown.enter.exact="handleSubmitKey"
            @keydown.shift.enter="onShiftEnter"
          />
          <el-button v-if="!isLoading" type="primary" @click="sendMessage">发送</el-button>
          <el-button v-else class="stop-btn" @click="stopGeneration">
            <el-icon class="stop-icon"><VideoPause /></el-icon>停止
          </el-button>
        </div>

        <input ref="imageInput" type="file" accept="image/*" multiple hidden @change="onImagePick" />
        <input ref="videoInput" type="file" accept="video/mp4,video/webm,video/quicktime,video/x-m4v" hidden @change="onVideoPick" />
        <input ref="docInput" type="file" accept=".md,.txt,.docx,.pdf" multiple hidden @change="onFilePick" />
      </footer>
      </template>

      <DocumentsView v-else-if="view === 'docs'" />
      <StatsView v-else-if="view === 'stats'" />
      <UsersView v-else-if="view === 'users'" />
      <SubmitView v-else-if="view === 'submit'" />
      <ModelSettingsView v-else-if="view === 'models'" />
    </section>

    <!-- 登录/注册/修改密码弹窗（不做独立跳转页） -->
    <LoginModal v-model:visible="loginVisible" :initial-tab="loginTab" @logged-in="onLoggedIn" />
  </AppShell>
</template>

<script setup>
import { ref, computed, nextTick, onMounted, onBeforeUnmount, watch } from 'vue'
import { DataAnalysis, Collection, User, Lock, Picture, Paperclip, Document, Upload, VideoPause, Cpu } from '@element-plus/icons-vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import AppShell from '../components/AppShell.vue'
import { marked } from 'marked'
import DOMPurify from 'dompurify'
import {
  streamChat, fetchHistory, fetchSessions, claimSessions, uploadAttachment, uploadVideo, deleteMessages,
  renameSession, deleteSession, sendFeedback,
} from '../api/sse.js'
import DocumentsView from './DocumentsView.vue'
import StatsView from './StatsView.vue'
import UsersView from './UsersView.vue'
import SubmitView from './SubmitView.vue'
import ModelSettingsView from './ModelSettingsView.vue'
import LoginModal from '../components/LoginModal.vue'
import { authState, isAdmin, logout, checkMe } from '../api/auth.js'

// ---- Markdown 渲染 ----
// marked 的输出**必须**过 DOMPurify：模型可能把用户输入里的 HTML 原样回吐，
// 直接 v-html 就是 XSS。另外只在 message.done 之后才渲染 —— 流式期间每 30ms
// 重解析一次 markdown 既费性能，也会把半截的 ** 符号渲染成一堆碎片。
marked.setOptions({ breaks: true, gfm: true })
const renderMd = (text) => {
  const html = marked.parse(String(text ?? ''))
  return DOMPurify.sanitize(typeof html === 'string' ? html : '')
}

// ---- 空态推荐问题：降低第一次使用的门槛 ----
const SUGGESTED = [
  '小鹅瘟怎么预防？',
  '雏鹅第一周育雏温度要多少度？',
  '鹅产蛋期饲料要注意什么？',
  '养鹅的成本和收益大概怎么样？',
]

// ---- 会话搜索：会话一多就找不到，纯前端过滤（列表本来就在内存里）----
const sessionQuery = ref('')
const filteredSessions = computed(() => {
  const q = sessionQuery.value.trim().toLowerCase()
  if (!q) return sessions.value
  return sessions.value.filter((s) => (s.title || '').toLowerCase().includes(q))
})

// 只有 http(s) 的才当链接渲染：知识库来源是文件路径，点了会 404
const isHttp = (u) => /^https?:\/\//i.test(String(u || ''))

// ---- 主区视图切换：chat 对话 / submit 投稿 / stats 看板 / docs 知识库 / users 用户管理 ----
const view = ref('chat')
const sidebarOpen = ref(false)   // 窄屏抽屉态（≤1024px 侧栏收起为抽屉）
const goView = (v) => {
  view.value = v
  sidebarOpen.value = false
}
const loginVisible = ref(false)
const loginTab = ref('login')

const openLogin = () => {
  loginTab.value = 'login'
  loginVisible.value = true
}
const openPassword = () => {
  loginTab.value = 'password'
  loginVisible.value = true
}

const sessions = ref([])
const sessionId = ref('')          // 当前会话 id
const draft = ref('')
const messages = ref([])
const isLoading = ref(false)
const msgList = ref(null)
const composerInput = ref(null)

// ---- 本浏览器创建过的会话 id 名单（存本地）----
// 用途有二：① 未登录时凭它向后端要自己的匿名会话（后端无认证，只能靠名单）
//           ② 登录瞬间交给后端"认领"——把匿名期的对话划归账号名下，换号不丢记录
const LOCAL_IDS_KEY = 'geo_local_sessions'
const localIds = ref(readLocalIds())

function readLocalIds() {
  try {
    const arr = JSON.parse(localStorage.getItem(LOCAL_IDS_KEY) || '[]')
    return Array.isArray(arr) ? arr.filter((x) => typeof x === 'string' && x) : []
  } catch {
    return []
  }
}

function rememberSession(sid) {
  if (!sid || localIds.value.includes(sid)) return
  localIds.value = [sid, ...localIds.value].slice(0, 200)   // 只留最近 200 条，防无限增长
  localStorage.setItem(LOCAL_IDS_KEY, JSON.stringify(localIds.value))
}

function clearLocalIds() {
  localIds.value = []
  localStorage.removeItem(LOCAL_IDS_KEY)
}

// ---- 待发送的图片 / 附件（多模态输入） ----
const pendingImages = ref([])   // [{name, dataUrl}] 纯前端持有，dataUrl 直接发给后端 VL
const pendingVideos = ref([])
const pendingFiles = ref([])    // [{filename, loading, text, error}] 上传解析出文本后随问题发
const imageInput = ref(null)
const videoInput = ref(null)
const docInput = ref(null)

const scrollToBottom = () => {
  nextTick(() => {
    if (msgList.value) {
      msgList.value.scrollTop = msgList.value.scrollHeight
    }
  })
}

// ---- 思考面板：以服务端下发的 steps 为唯一真相源 ----
// 以前是前端按事件类型自己推断该画哪个节点（beginStage/finishStage），与引擎真实
// 路径是两套实现，必然漂移：判官未过但引擎不改写时，面板会多出一个从未执行过的
// "改述"节点；联网搜索节点又因为后端没折叠进 thinking，切会话回看时凭空消失。
// 现在服务端把思考步骤随事件下发，前端只负责渲染 —— 实时看到的与回看的是同一份。
const currentAssistant = () => {
  for (let i = messages.value.length - 1; i >= 0; i--) {
    if (messages.value[i].role === 'assistant') return messages.value[i]
  }
  return null
}

// ============ 打字机引擎：思考过程与回答都逐字打出 ============
// 思考行由 syncSteps 按服务端快照增删；文案更新时游标回退到公共前缀平滑续打。
// 回答项 {kind:'ans', text} 逐字拼进 content。done 后 fastMode 加速消化。
const typeQueue = []
let typeTimer = null
let fastMode = false
let afterDrained = null
let webDeadline = 0           // 联网搜索倒计时截止时间戳（0 = 未在倒计时）
let webTimer = null

const enqueue = (item) => {
  typeQueue.push(item)
  ensureTyper()
}

const ensureTyper = () => {
  if (!typeTimer) typeTimer = setTimeout(typeTick, fastMode ? 14 : 30)
}

const stopTyper = () => {
  if (typeTimer) { clearTimeout(typeTimer); typeTimer = null }
  fastMode = false
  afterDrained = null
}

const stopWebCountdown = () => {
  if (webTimer) { clearInterval(webTimer); webTimer = null }
  webDeadline = 0
}

const commonPrefixLen = (a, b) => {
  let i = 0
  while (i < a.length && i < b.length && a[i] === b[i]) i++
  return i
}

// 新开一行思考：立即逐字打出"标签 + 说明"
const beginStage = (label, detail) => {
  const last = currentAssistant()
  if (!last) return null
  if (!last.thinking) { last.thinking = []; last.thinkingCollapsed = false }
  const line = { label: '', detail: '', _labelFull: label, _full: detail, pending: true }
  const item = { kind: 'think', line, phase: 'label', pos: 0 }
  line._item = item
  last.thinking.push(line)
  enqueue(item)
  return line
}

// 行文案更新：游标回退到公共前缀平滑续打；该行若已打完出队，则重新排队补打
const replaceStageText = (line, newText) => {
  const common = commonPrefixLen(line._full, newText)
  line._full = newText
  const item = line._item
  if (!item) return
  if (typeQueue.indexOf(item) >= 0) {
    if (item.phase === 'detail' && item.pos > common) item.pos = common
  } else {
    item.phase = 'detail'
    item.pos = common
    enqueue(item)
  }
}

// 服务端思考步骤快照 → thinking 行（多退少补；文案变了平滑更新）
const syncSteps = (steps) => {
  if (!Array.isArray(steps) || !steps.length) return
  const last = currentAssistant()
  if (!last) return
  if (!last.thinking) { last.thinking = []; last.thinkingCollapsed = false }
  const cur = last.thinking
  if (cur.length > steps.length) cur.splice(steps.length)
  steps.forEach((s, i) => {
    const label = s.label || '处理'
    const detail = s.detail || ''
    const line = cur[i]
    if (!line) {
      beginStage(label, detail)
      return
    }
    if (line._labelFull !== label) {
      line._labelFull = label
      line.label = label
    }
    if (line._full !== detail) replaceStageText(line, detail)
  })
  // 只有最后一行还"进行中"（done / clarify 之后全部收尾）
  cur.forEach((l, i) => { l.pending = !streamSettled && i === cur.length - 1 })
}

// 收尾：所有思考行都不再显示进行中
const finishAllStages = () => {
  const last = currentAssistant()
  if (last && last.thinking) last.thinking.forEach((l) => { l.pending = false })
}

const typeTick = () => {
  typeTimer = null
  const item = typeQueue[0]
  const last = currentAssistant()

  if (!item) {
    if (afterDrained) { const cb = afterDrained; afterDrained = null; cb() }
    return
  }
  // 消息被切走（换会话/新建）时打字机没有承载对象：清队收工。
  // 以前这里只是 return，队列永久积压 → afterDrained 永不触发 → 一直显示"输出中"。
  if (!last) {
    typeQueue.length = 0
    stopTyper()
    return
  }

  const step = fastMode ? 8 : 2   // 加速档一次吐 8 字，正常档 2 字

  if (item.kind === 'think') {
    const line = item.line
    if (item.phase === 'label') {        // 先逐字打标签
      item.pos += 1
      line.label = line._labelFull.slice(0, item.pos)
      if (item.pos >= line._labelFull.length) { item.phase = 'detail'; item.pos = 0 }
    } else {                             // 再逐字打详情（_full 可被实时替换）
      item.pos += step
      line.detail = line._full.slice(0, item.pos)
      // 打完就出队。以前这里额外要求 !line.pending，而 pending 行永远等不到出队 ——
      // 一旦队首压着这样一行，整条队列就再也不前进，界面永久卡在"输出中"。
      if (item.pos >= line._full.length) typeQueue.shift()
    }
  } else if (item.kind === 'ans') {
    if (item.base === undefined) item.base = last.content || ''
    item.pos = (item.pos || 0) + step
    last.pending = false
    last.content = item.base + item.text.slice(0, item.pos)
    if (item.pos >= item.text.length) typeQueue.shift()
  }

  scrollToBottom()
  ensureTyper()
}

// ---- 收起/展开 ----
const toggleThinking = (message) => {
  message.thinkingCollapsed = !message.thinkingCollapsed
}
const toggleSources = (message) => {
  message.showSources = !message.showSources
}

// 阶段徽章配色：检索族=蓝 判定/自评=琥珀 改述/生成=紫 联网=青
// 画哪些节点由后端 steps 决定，这里只负责给已知标签配色，未知标签退回蓝色
const stepClass = (label) => ({
  看图: 'step-search',
  理解: 'step-search',
  检索: 'step-search',
  判定: 'step-judge',
  自评: 'step-self',
  改述: 'step-rewrite',
  生成: 'step-rewrite',
  联网: 'step-web',
}[label] || 'step-search')

const handleSubmitKey = (e) => {
  if (e.isComposing) return   // 中文输入法回车选词：不拦、不发送
  e.preventDefault()
  if (!isLoading.value) sendMessage()
}

// Shift+Enter 在光标处插换行（直接 draft += '\n' 会把光标甩到末尾）
const onShiftEnter = (e) => {
  e.preventDefault()
  const ta = composerInput.value?.textarea
  if (!ta) { draft.value += '\n'; return }
  const start = ta.selectionStart ?? draft.value.length
  const end = ta.selectionEnd ?? start
  draft.value = draft.value.slice(0, start) + '\n' + draft.value.slice(end)
  nextTick(() => {
    ta.focus()
    ta.selectionStart = ta.selectionEnd = start + 1
  })
}

// ---- 生成 session id ----
const newSessionId = () => `s-${Date.now()}-${Math.floor(Math.random() * 1000)}`

const createSession = () => {
  sessionId.value = newSessionId()
  rememberSession(sessionId.value)
  messages.value = []
  draft.value = ''
  view.value = 'chat'   // 新建会话即回到对话视图（侧边栏顶部是会话区，没有"对话"导航项）
  sidebarOpen.value = false
}

const switchSession = async (sid) => {
  if (isLoading.value) return
  sessionId.value = sid
  view.value = 'chat'   // 点会话 = 回到对话（从看板/知识库切回也是同样路径）
  sidebarOpen.value = false
  messages.value = []
  // 编辑中的输入属于上个会话，切走即清空（预览条/草稿不跨会话残留）
  draft.value = ''
  pendingImages.value = []
  pendingVideos.value = []
  pendingFiles.value = []
  try {
    const history = await fetchHistory(sid)
    history.forEach((m) => {
      messages.value.push({
        id: m.id,             // 带上消息 id，历史消息也能"重新生成"
        role: m.role,
        content: m.content,
        sources: m.sources || [],
        // 回看历史同样要能提示"来自网络"：落库的 sources 带 origin，据此还原
        webUsed: (m.sources || []).some((s) => s.origin === 'web'),
        // 本人对这条回答的评价（后端按当前身份过滤），回看时高亮已选
        feedback: (m.feedback && m.feedback.rating) || '',
        elapsedMs: m.elapsed_ms || 0,
        selfcheck: m.selfcheck || null,       // 生成后自评结果（回看时同样提示"部分回答"）
        // 思考过程已随消息落库，切回会话可展开回看（默认折叠）
        thinking: (m.thinking || []).map((t) => ({ label: t.label, detail: t.detail })),
        thinkingCollapsed: true,
        clarify: m.msg_type === 'clarify',   // 历史里的反问轮仍按反问样式渲染
        images: m.images || [],              // 落库图片 URL，切会话回看不再丢
        videos: m.videos || [],
        attachments: m.files || [],          // 附件（filename + url）
        done: true,
      })
    })
  } catch (error) {
    console.error('加载历史失败:', error)
  }
  scrollToBottom()
}

// ---- 附件上限（与后端 chat.py 校验一致）----
const MAX_IMAGE_MB = 5
const MAX_IMAGE_COUNT = 4
const MAX_FILE_MB = 10
const MAX_VIDEO_MB = 200

// ---- 图片选择/粘贴：读成 data URL，后端 VL 模型直接吃 ----
const addImageFiles = (files) => {
  for (const file of files) {
    if (pendingImages.value.length >= MAX_IMAGE_COUNT) {
      ElMessage.warning(`一次最多附 ${MAX_IMAGE_COUNT} 张图片，「${file.name || '粘贴图片'}」未添加`)
      break
    }
    if (file.size > MAX_IMAGE_MB * 1024 * 1024) {
      ElMessage.warning(`「${file.name || '粘贴图片'}」超过 ${MAX_IMAGE_MB}MB，未添加`)
      continue
    }
    const name = file.name || `粘贴图片-${Date.now()}.png`
    const reader = new FileReader()
    reader.onload = () => pendingImages.value.push({ name, dataUrl: reader.result })
    reader.onerror = () => ElMessage.error(`「${name}」读取失败`)
    reader.readAsDataURL(file)
  }
}

const onImagePick = (e) => {
  const files = [...(e.target.files || [])]
  e.target.value = ''   // 清掉选择状态，同一张图可重复选
  addImageFiles(files)
}

const onPaste = (e) => {
  const items = [...(e.clipboardData?.items || [])]
  const images = items
    .filter((item) => item.kind === 'file' && item.type.startsWith('image/'))
    .map((item) => item.getAsFile())
    .filter(Boolean)
  if (!images.length) return
  e.preventDefault()
  addImageFiles(images)
}

// Element Plus 的输入框会在不同版本把 paste 事件挂在不同层级，
// 直接给内部 textarea 绑定，确保从微信/截图工具复制的图片都能识别。
let pasteTarget = null
const bindPaste = () => {
  const target = composerInput.value?.textarea
  if (!target || target === pasteTarget) return
  pasteTarget?.removeEventListener('paste', onPaste)
  target.addEventListener('paste', onPaste)
  pasteTarget = target
}
const unbindPaste = () => {
  pasteTarget?.removeEventListener('paste', onPaste)
  pasteTarget = null
}

const onVideoPick = async (e) => {
  const file = e.target.files?.[0]
  e.target.value = ''
  if (!file) return
  if (!authState.user) { openLogin(); return }
  if (file.size > MAX_VIDEO_MB * 1024 * 1024) {
    ElMessage.warning(`「${file.name}」超过 ${MAX_VIDEO_MB}MB，未添加`)
    return
  }
  const entry = { filename: file.name, url: '', loading: true, error: '' }
  pendingVideos.value = [entry]
  try {
    const response = await uploadVideo(file)
    entry.filename = response.filename
    entry.url = response.url
  } catch (error) {
    entry.error = error.message || '上传失败'
    ElMessage.error(`「${entry.filename}」${entry.error}`)
  } finally {
    entry.loading = false
  }
}

// ---- 文件选择：先传后端解析成文本，随问题一起发（只当轮上下文，不入知识库） ----
const onFilePick = async (e) => {
  const files = [...(e.target.files || [])]
  e.target.value = ''
  if (!files.length) return
  // 附件解析接口要求登录（后端 get_current_user 强制），未登录就先引导登录。
  // 否则选完文件只会拿到 401，用户只看到一句"解析失败"，根本猜不到是没登录。
  if (!authState.user) { openLogin(); return }
  for (const file of files) {
    if (file.size > MAX_FILE_MB * 1024 * 1024) {
      ElMessage.warning(`「${file.name}」超过 ${MAX_FILE_MB}MB，未添加`)
      continue
    }
    pendingFiles.value.push({ filename: file.name, loading: true, text: '', error: '' })
    // 必须取数组里的响应式代理再改属性；持有裸对象引用改属性不会触发更新，
    // 且中途被用户删掉的条目（不在数组里）改了也无害。
    const entry = pendingFiles.value[pendingFiles.value.length - 1]
    try {
      const r = await uploadAttachment(file)
      entry.filename = r.filename
      entry.text = r.text || ''
      entry.url = r.url || ''   // 落盘 URL 随问题回传，后端记进 chat_assets（历史回看）
      entry.loading = false
    } catch (err) {
      entry.loading = false
      entry.error = err.message || '解析失败'
      // 把真实原因（未登录 / 格式不支持 / 超限 / 服务异常）弹出来，
      // 不能只在 chip 上留一句固定的"解析失败"
      ElMessage.error(`「${entry.filename}」${entry.error}`)
    }
  }
}

const removeImage = (i) => pendingImages.value.splice(i, 1)
const removeVideo = (i) => pendingVideos.value.splice(i, 1)
const removeFile = (i) => pendingFiles.value.splice(i, 1)

const sendMessage = () => {
  if (isLoading.value) return
  if (!authState.user) { openLogin(); return }   // 未登录：拦截并引导登录（后端已强制）
  // 解析中的附件先等一下。原来这里是静默 return —— 点了发送毫无反应，
  // 用户会以为附件已经发出去了，所以改成明确提示。
  if (pendingFiles.value.some((f) => f.loading) || pendingVideos.value.some((v) => v.loading)) {
    ElMessage.warning('附件或视频还在处理中，稍等一下再发送')
    return
  }
  // 解析失败的附件在下面会被排除，这里必须明说，不能悄悄丢掉
  const failed = pendingFiles.value.filter((f) => f.error)
  if (failed.length) {
    ElMessage.warning(
      `${failed.length} 个附件未解析成功，本次已跳过：「${failed.map((f) => f.filename).join('、')}」`,
    )
  }
  const text = draft.value.trim()
  const images = pendingImages.value.map((p) => p.dataUrl)
  const videos = pendingVideos.value.filter((v) => !v.loading && !v.error && v.url)
    .map((v) => ({ filename: v.filename, url: v.url }))
  const attachments = pendingFiles.value
    .filter((f) => !f.loading && !f.error && f.text)
    .map((f) => ({ filename: f.filename, text: f.text, url: f.url || '' }))
  // 文字 / 图片 / 附件，三者有其一即可提问（后端校验已同步放宽）
  if (!text && images.length === 0 && videos.length === 0 && !attachments.length) return
  if (!sessionId.value) sessionId.value = newSessionId()
  rememberSession(sessionId.value)   // 记进本地名单：未登录时靠它找回，登录时靠它认领

  const payload = {
    message: text,
    session_id: sessionId.value,
    domain: 'goose',
    images,
    videos,
    attachments,
  }
  draft.value = ''
  pendingImages.value = []
  pendingVideos.value = []
  pendingFiles.value = []
  runStream(payload)
}

// ---- 编辑已发送问题：回滚当前轮次，恢复文字和多模态附件到输入框 ----
const editMessage = async (index) => {
  if (isLoading.value) return
  const userMsg = messages.value[index]
  if (!userMsg || userMsg.role !== 'user') return
  const stripTags = (s) => (s || '').replace(/^(\[图片×\d+\]\s*)?(\[视频×\d+\]\s*)?(\[附件：[^]]*\]\s*)*/, '')
  const payload = userMsg.payload || {
    message: stripTags(userMsg.content),
    session_id: sessionId.value,
    domain: 'goose',
    images: userMsg.images || [],
    videos: userMsg.videos || [],
    attachments: userMsg.attachments || [],
  }
  let afterId = 0
  for (let i = index - 1; i >= 0; i--) {
    if (messages.value[i].id) { afterId = messages.value[i].id; break }
  }
  try {
    await deleteMessages(sessionId.value, afterId)
  } catch (err) {
    ElMessage.error(`编辑失败，历史回滚未完成：${err.message}`)
    return
  }
  messages.value.splice(index)
  draft.value = payload.message || ''
  pendingImages.value = (payload.images || []).map((src, i) => ({
    name: `图片${i + 1}`,
    dataUrl: src,
  }))
  pendingVideos.value = (payload.videos || []).map((video) => ({
    ...video, loading: false, error: '',
  }))
  pendingFiles.value = (payload.attachments || []).map((file) => ({
    ...file, loading: false, error: '', text: file.text || '',
  }))
  await nextTick()
  composerInput.value?.textarea?.focus()
  ElMessage.success('已恢复到输入框，可以修改后重新发送')
}

// ---- 当轮流的句柄与收尾态（runStream 闭包外的模块级引用，供 stopGeneration 用） ----
let activeStream = null
let streamSettled = false
let pendingFinalize = null

// ---- 发问 + 流式渲染（sendMessage 与 regenerate 共用） ----
const runStream = (payload) => {
  // 重置上一轮可能残留的打字队列
  typeQueue.length = 0
  stopTyper()
  stopWebCountdown()
  streamSettled = false
  pendingFinalize = null

  messages.value.push({
    role: 'user',
    content: payload.message || '',
    images: payload.images || [],
    videos: payload.videos || [],
    attachments: payload.attachments || [],
    payload,                    // 留给"重新生成"复用
  })
  const userMsg = messages.value[messages.value.length - 1]   // 响应式代理，done 时要写 id

  // assistant 占位：思考过程与主回答都挂在它下面
  messages.value.push({
    role: 'assistant',
    content: '',
    pending: true,
    thinking: [],
    thinkingCollapsed: false,
  })
  isLoading.value = true

  // 本轮是否已收到 done/clarify（决定 onEnd 收尾与否）
  let gotFinal = false

  // 统一失败收尾：复位所有状态并把错误写进气泡（绝不再"永久思考中"）
  const failStream = (msg) => {
    if (streamSettled) return
    streamSettled = true
    gotFinal = true
    typeQueue.length = 0
    stopTyper()
    stopWebCountdown()
    finishAllStages()
    const last = currentAssistant()
    if (last) {
      last.content = msg
      last.error = true
      last.done = true
      last.pending = false
      last.thinkingCollapsed = true
    }
    isLoading.value = false
    activeStream = null
  }

  // 事件处理器只做两件事：① syncSteps 把服务端下发的思考步骤画出来
  // ② 更新这条消息自身的状态。节点该不该出现、文案是什么，全部由引擎决定 ——
  // 前端不再自己推断，也就不可能画出引擎没走过的节点。
  const source = streamChat(payload, {
    retrieve: (data) => syncSteps(data.steps),
    judge: (data) => syncSteps(data.steps),
    rewrite: (data) => syncSteps(data.steps),
    web_search: (data) => {
      syncSteps(data.steps)
      if (data.status !== 'searching') {
        stopWebCountdown()
        return
      }
      // 联网期间没有别的进度可显示，用后端给的总时长上限做倒计时，
      // 免得用户对着"正在联网搜索"干等（实测不设上限时单次跑了 30 秒）
      stopWebCountdown()
      const secs = Math.max(1, Math.round((data.timeout_ms || 12000) / 1000))
      webDeadline = Date.now() + secs * 1000
      const render = () => {
        const last = currentAssistant()
        const line = last && last.thinking && last.thinking[last.thinking.length - 1]
        if (!line || line._labelFull !== '联网') return
        const left = Math.max(0, Math.ceil((webDeadline - Date.now()) / 1000))
        replaceStageText(line, `知识库未命中，正在联网搜索…剩余 ${left} 秒`)
      }
      render()
      webTimer = setInterval(() => {
        if (!webDeadline || Date.now() >= webDeadline) { stopWebCountdown(); return }
        render()
      }, 1000)
    },
    clarify: (data) => {
      // 判官判定问题模糊：本轮不硬答，反问用户（后端已落库，多轮历史不断链）
      syncSteps(data.steps)
      const last = currentAssistant()
      if (last) {
        last.clarify = true
        last.content = data.question || '您的问题有点模糊，能补充一下具体想了解的内容吗？'
        last.related = data.related || []   // 反问附带知识库最接近的线索，不空手
        last.done = true
        last.pending = false
        last.thinkingCollapsed = true
      }
      if (data.user_msg_id) userMsg.id = data.user_msg_id
      gotFinal = true
      streamSettled = true
      stopWebCountdown()
      finishAllStages()
      isLoading.value = false
      activeStream = null
      source.close()
      refreshSessions()
    },
    token: ({ delta }) => {
      // 思考行不再由 token 兜底收尾：步骤完全由 syncSteps 按服务端快照维护
      if (delta) enqueue({ kind: 'ans', text: delta })
    },
    selfcheck: (data) => {
      // 生成后自评不达标：记在思考步骤里（答案已在流式输出中，只提示不重跑）
      syncSteps(data.steps)
      const last = currentAssistant()
      if (last) last.selfcheck = data
    },
    done: (data) => {
      // 回答已生成完：加速消化队列里积压的字符，打完后收尾收合
      gotFinal = true
      stopWebCountdown()
      syncSteps(data.steps)
      const finalize = () => {
        if (streamSettled) return
        streamSettled = true
        pendingFinalize = null
        // 收尾所有思考行：不置 false 的话残留的 pending 行会让"正在思考"一直亮着
        finishAllStages()
        const last = currentAssistant()
        if (last) {
          last.content = data.answer || last.content || ''
          last.sources = data.sources || []
          // 本轮是否走了联网兜底：优先信后端的显式标记，退化为"来源里带 web"
          last.webUsed = data.web_used === true || (data.sources || []).some((s) => s.origin === 'web')
          if (data.selfcheck) last.selfcheck = data.selfcheck
          last.queryProfile = data.query_profile || {}
          last.done = true
          last.pending = false
          last.thinkingCollapsed = true
          if (data.assistant_msg_id) last.id = data.assistant_msg_id
          last.elapsedMs = data.elapsed_ms || 0
        }
        if (data.user_msg_id) userMsg.id = data.user_msg_id
        isLoading.value = false
        activeStream = null
        source.close()
        scrollToBottom()
        refreshSessions()
      }
      fastMode = true
      if (typeQueue.length === 0 && !typeTimer) {
        fastMode = false
        finalize()
      } else {
        afterDrained = finalize
        pendingFinalize = finalize    // 打字期间点「停止」直接跳到收尾，不丢答案
        ensureTyper()
      }
    },
    error: (data) => {
      failStream(data.message || '抱歉，发生了系统错误。')
    },
    onError: (err) => {
      failStream(err?.message || '网络异常，未能连上服务。')
    },
    onEnd: () => {
      // 流关闭但没等到 done/error（断线/后端中途崩）：别让用户卡在"正在思考"
      if (!gotFinal) failStream('连接中断，未能收到完整回答，请重新提问。')
    },
  })
  activeStream = source
}

// ---- 空态推荐问题：填进草稿并直接发 ----
const askSuggested = (q) => {
  if (isLoading.value) return
  draft.value = q
  sendMessage()
}

// ---- 复制回答：优先用 Clipboard API，非 https/无权限时退回 textarea 兜底 ----
const copyAnswer = async (message) => {
  const text = message.content || ''
  if (!text) return
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text)
    } else {
      const ta = document.createElement('textarea')
      ta.value = text
      ta.style.position = 'fixed'
      ta.style.opacity = '0'
      document.body.appendChild(ta)
      ta.select()
      document.execCommand('copy')
      document.body.removeChild(ta)
    }
    ElMessage.success('已复制回答')
  } catch {
    ElMessage.warning('复制失败，请手动选中复制')
  }
}

// ---- 回答反馈 👍/👎：同一人对同一条消息只保留一条，再点即覆盖 ----
const rate = async (message, rating) => {
  if (!message.id || isLoading.value) return
  try {
    await sendFeedback({ messageId: message.id, sessionId: sessionId.value, rating })
    message.feedback = rating
    ElMessage.success(rating === 'up' ? '感谢反馈' : '已记录，会用于改进知识库')
  } catch (e) {
    ElMessage.error(e.message)
  }
}

// ---- 会话重命名 ----
const onRename = async (s) => {
  let value
  try {
    const r = await ElMessageBox.prompt('给这个会话取个名字', '重命名会话', {
      inputValue: s.title,
      inputValidator: (v) => (v && v.trim() ? true : '标题不能为空'),
      confirmButtonText: '保存',
      cancelButtonText: '取消',
    })
    value = r.value
  } catch {
    return                                   // 取消
  }
  try {
    await renameSession(s.session_id, value.trim())
    s.title = value.trim()                   // 就地更新，省一次列表请求
    ElMessage.success('已重命名')
  } catch (e) {
    ElMessage.error(e.message)
  }
}

// ---- 会话整删（消息 + 标题 + 反馈一起清）----
const onDelete = async (s) => {
  try {
    await ElMessageBox.confirm(
      `删除会话「${s.title}」？该会话的全部问答记录会一并删除，不可恢复。`,
      '删除会话',
      { type: 'warning', confirmButtonText: '删除', cancelButtonText: '取消',
        confirmButtonClass: 'el-button--danger' },
    )
  } catch {
    return                                   // 取消
  }
  try {
    await deleteSession(s.session_id)
    ElMessage.success('已删除')
    // 删的正是当前打开的会话 → 开一个新的，别让主面板停留在已删数据上
    if (s.session_id === sessionId.value) createSession()
    refreshSessions()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

// ---- 停止生成：断开流，保留已打出的部分 ----
const stopGeneration = () => {
  if (pendingFinalize) {          // done 已收到、只是还在打字：直接跳到收尾（答案完整）
    pendingFinalize()
    return
  }
  if (streamSettled) return
  streamSettled = true
  const wasLoading = isLoading.value
  if (activeStream) activeStream.close()
  activeStream = null
  typeQueue.length = 0
  stopTyper()
  stopWebCountdown()
  finishAllStages()
  const last = currentAssistant()
  if (last) {
    if (!last.content) last.content = '（已停止生成）'
    last.done = true
    last.pending = false
    last.thinkingCollapsed = true
  }
  isLoading.value = false
  if (wasLoading) refreshSessions()   // 后端可能已落库提问，会话列表同步一下
}

// ---- 重新生成：后端回滚到提问前，前端删两条消息重跑 ----
const regenerate = async (index) => {
  if (isLoading.value) return
  const userMsg = messages.value[index - 1]
  if (!userMsg || userMsg.role !== 'user') return

  // 剥掉落库时加的多模态标记前缀（[图片×N] [附件：..]），还原纯文本问题
  const stripTags = (s) => (s || '').replace(/^(\[图片×\d+\]\s*)?(\[视频×\d+\]\s*)?(\[附件：[^]]*\]\s*)*/, '')

  // 本轮消息存了原 payload；历史消息就地重建：图片用落库 URL（后端转 base64 喂 VL）、
  // 附件带 url（后端从落盘文件重新解析文本），不再"切了会话就丢多模态"
  const payload = userMsg.payload || {
    message: stripTags(userMsg.content),
    session_id: sessionId.value,
    domain: 'goose',
    images: userMsg.images || [],
    videos: userMsg.videos || [],
    attachments: (userMsg.attachments || []).map((f) => ({ filename: f.filename, url: f.url || '' })),
  }
  if (!payload.message && !(payload.images || []).length && !(payload.videos || []).length) return
  payload.session_id = sessionId.value

  // 库里回滚：截断到这一问之前（after_id = 该轮之前最后一条落库消息），
  // 提问没落过库（当轮就失败）则库里本就停在同一位置，回滚是幂等的。
  // 回滚失败必须中止：否则前端删了消息而库里还在，历史从此分叉。
  let afterId = 0
  for (let i = index - 2; i >= 0; i--) {
    if (messages.value[i].id) { afterId = messages.value[i].id; break }   // 跳过没落库的失败轮
  }
  if (sessionId.value) {
    try {
      await deleteMessages(sessionId.value, afterId)
    } catch (err) {
      ElMessage.error(`历史回滚失败，已取消重新生成：${err.message}`)
      return
    }
  }

  // 后端删掉了 after_id 之后的所有消息，前端必须同步删到同一位置（含这一对之后的轮次）
  messages.value.splice(index - 1)
  runStream(payload)
}

const refreshSessions = async () => {
  try {
    // 未登录：带上本浏览器的会话名单，只看自己创建的匿名会话（后端按 ids 白名单过滤）
    // 已登录：不带名单，交给后端按 user_id 过滤
    sessions.value = await fetchSessions(authState.user ? [] : localIds.value)
  } catch (error) {
    console.error('刷新会话列表失败:', error)
  }
}

// 登录成功回调：先认领匿名期的会话（划归账号名下，换号/重登不丢记录），再刷新列表
const onLoggedIn = async () => {
  const ids = [...localIds.value]
  if (ids.length) {
    try {
      await claimSessions(ids)      // 幂等：只认领仍无归属的匿名会话
      clearLocalIds()               // 已归到账号名下，本地名单使命完成
    } catch (error) {
      console.error('会话认领失败:', error)
    }
  }
  await refreshSessions()
}

onMounted(() => {
  refreshSessions()
  checkMe()   // 刷新后校验本地登录态（管理入口显隐依据）
  nextTick(bindPaste)
})

watch(() => view.value, (v) => {
  if (v === 'chat') nextTick(bindPaste)
  else unbindPaste()
})

onBeforeUnmount(unbindPaste)

// 登录态变化，两件事：
//   ① 权限不够的视图退回对话（票失效被踢、admin 被降级等）
//   ② **换账号必须重拉会话列表** —— 会话归属随身份变，不重拉就会残留上一个
//      账号的会话，表现为"换号后侧栏还是旧会话，点一下才刷新"
watch(() => authState.user, async (u, prev) => {
  const allowed = {
    chat: true,
    submit: !!u,                        // 登录即可投稿
    stats: !!u && u.role === 'admin',    // 数据看板收归管理员
    docs: !!u && u.role === 'admin',     // admin 专属
    users: !!u && u.role === 'admin',    // admin 专属
    models: !!u && u.role === 'admin',   // admin 专属
  }
  if (!allowed[view.value]) view.value = 'chat'

  const uid = u?.id ?? null
  const prevUid = prev?.id ?? null
  if (uid === prevUid) return          // 同账号（如刷新后 /me 回填）不重拉，省一次请求

  if (u) {
    await onLoggedIn()                 // 登录 / 换号：认领 + 刷新
  } else {
    // 退出登录：复位界面。上个账号的会话属于那个账号，匿名身份不该再看到，
    // 所以列表和对话内容都要清干净（本地名单在登录时已清，此处退化为纯匿名态）
    sessions.value = []
    messages.value = []
    sessionId.value = ''
    view.value = 'chat'
    await refreshSessions()
  }
})
</script>

<style scoped>
/* 侧栏：新会话 / 历史会话 / 系统功能 / 个人区，自上而下一条线 */
.side-bar {
  width: 100%;
  height: 100%;
  background: var(--nav);
  border-right: 0;
  padding: 18px 14px 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  box-sizing: border-box;
  overflow: hidden;
  min-height: 0;      /* 允许压缩，内部会话列表才能滚 */
}

/* 历史会话块：占据侧栏剩余高度，条目多时自己滚 */
.session-block {
  display: flex;
  flex-direction: column;
  flex: 1 1 auto;
  min-height: 0;
}

.session-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  padding: 0 4px 6px;
  font-size: 0.76rem;
  font-weight: 500;
  letter-spacing: .02em;
  color: var(--nav-muted);
  flex-shrink: 0;
}

.session-count {
  font-size: 0.7rem;
  color: var(--nav-muted);
  font-variant-numeric: tabular-nums;
}

.session-search {
  margin-bottom: 6px;
  flex-shrink: 0;
}

.session-search :deep(.el-input__wrapper) {
  background: rgba(255, 255, 255, .1);
  box-shadow: 0 0 0 1px rgba(255, 255, 255, .1) inset;
}

.session-search :deep(.el-input__inner) {
  color: var(--nav-ink);
}

.session-search :deep(.el-input__inner::placeholder) {
  color: var(--nav-muted);
}

/* 悬停才出现的重命名/删除：平时不占视觉，鼠标上来才露出 */
.session-acts {
  display: none;
  align-items: center;
  gap: 2px;
  flex-shrink: 0;
}

.session-item:hover .session-acts { display: inline-flex; }
.session-item:hover .session-meta { display: none; }

.session-act {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 20px;
  height: 20px;
  border-radius: var(--radius-xs);
  font-size: 0.76rem;
  color: var(--nav-muted);
  cursor: pointer;
}

.session-act:hover {
  color: var(--nav);
  background: var(--nav-ink);
}

.session-act.danger:hover {
  color: var(--danger);
  background: var(--danger-soft);
}

.new-session-btn {
  padding: 10px 12px;
  border: 1px solid rgba(255, 255, 255, .2);
  background: var(--nav-ink);
  color: var(--nav);
  border-radius: var(--radius-sm);
  cursor: pointer;
  font-weight: 600;
  font-size: 0.9rem;
}

.new-session-btn:hover {
  background: var(--on-accent);
  box-shadow: 0 8px 18px -14px rgba(0, 0, 0, .9);
}

.session-list {
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 2px;
  flex: 1 1 auto;     /* 占满会话块剩余高度，条目多时栏内滚动 */
  min-height: 0;
  padding: 0;
}

.session-empty {
  padding: 12px 4px;
  font-size: 0.8rem;
  line-height: 1.6;
  color: var(--faint);
}

.session-item {
  padding: 9px 10px;
  border-radius: var(--radius-xs);
  cursor: pointer;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  border: 1px solid transparent;
}

.session-item:hover {
  background: rgba(255, 255, 255, .08);
}

.session-item.active {
  background: rgba(255, 255, 255, .14);
  border-color: rgba(255, 255, 255, .12);
}

.session-title {
  font-size: 0.88rem;
  color: var(--nav-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  flex: 1;
}

.session-meta {
  font-size: 0.72rem;
  color: var(--nav-muted);
  white-space: nowrap;
}

/* ---- 侧栏系统功能区（会话区下方，分区隔离） + 底部个人区 ---- */
.side-nav {
  display: flex;
  flex-direction: column;
  gap: 4px;
  border-top: 1px solid rgba(255, 255, 255, .12);
  padding-top: 12px;
  flex-shrink: 0;   /* 导航区固定高度，不参与压缩 */
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 9px;
  padding: 9px 12px;
  border-radius: var(--radius-xs);
  cursor: pointer;
  font-size: 0.88rem;
  color: var(--nav-ink);
  border: 1px solid transparent;
}

.nav-item .el-icon {
  font-size: 1rem;
  color: var(--nav-muted);
}

.nav-item:hover {
  background: rgba(255, 255, 255, .08);
}

.nav-item.active {
  background: var(--nav-ink);
  border-color: transparent;
  color: var(--nav);
  font-weight: 600;
}

.nav-item.active .el-icon {
  color: var(--accent);
}

.side-foot {
  margin-top: auto;   /* 个人区沉底：会话列表不再撑满，底部对齐改由这里保证 */
  border-top: 1px solid rgba(255, 255, 255, .12);
  padding-top: 12px;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.login-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 7px;
  padding: 8px 12px;
  border: 1px solid rgba(255, 255, 255, .24);
  background: transparent;
  border-radius: var(--radius-xs);
  cursor: pointer;
  font-size: 0.85rem;
  color: var(--nav-ink);
}

.login-btn:hover {
  background: rgba(255, 255, 255, .1);
}

.user-chip {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 2px 2px 0;
}

.user-avatar {
  width: 30px;
  height: 30px;
  border-radius: 50%;
  background: var(--signal);
  color: var(--nav-ink);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.8rem;
  font-weight: 700;
  flex-shrink: 0;
}

.user-name {
  flex: 1;
  font-size: 0.85rem;
  color: var(--nav-ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.role-badge {
  font-size: 0.68rem;
  color: var(--nav);
  background: var(--accent-mist);
  border-radius: 999px;
  padding: 1px 7px;
  flex-shrink: 0;
}

.foot-actions {
  display: flex;
  gap: 12px;
  padding-left: 2px;
}

.foot-link {
  font-size: 0.78rem;
  color: var(--nav-muted);
  cursor: pointer;
}

.foot-link:hover {
  color: var(--nav-ink);
}

.foot-link.danger:hover {
  color: var(--danger);
}

/* ---- 主列 ---- */
.main-col {
  display: flex;
  flex: 1;
  flex-direction: column;
  min-width: 0;
  min-height: 0;      /* 允许被 grid 行压缩，消息列表才能获得有限高度去滚动 */
  overflow: hidden;
  background: var(--bg);
}

.chat-header {
  padding: 19px var(--page-gutter);
  border-bottom: 1px solid var(--line);
  background: rgba(255, 255, 255, .88);
}

.chat-header h1 {
  width: min(100%, var(--content-max));
  margin: 0 auto;
  color: var(--ink);
  font-size: 1.08rem;
  font-weight: 700;
  letter-spacing: -.02em;
}

.message-list {
  flex: 1;
  overflow-y: auto;
  padding: 28px var(--page-gutter);
  display: flex;
  flex-direction: column;
  gap: 18px;
  min-height: 0;      /* flex 子项溢出坑：不设会被内容撑开而不滚 */
}

.welcome {
  margin: auto;               /* flex 容器里垂直水平居中，空态像首页 */
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  text-align: center;
  padding: 24px;
}

.welcome-logo {
  padding: 6px 10px;
  border-radius: var(--radius-pill);
  background: var(--accent-soft);
  font-size: .76rem;
  font-weight: 700;
  color: var(--signal);
  letter-spacing: .08em;
  text-transform: uppercase;
}

.welcome-title {
  font-size: clamp(1.65rem, 2.7vw, 2.35rem);
  font-weight: 720;
  color: var(--ink);
  letter-spacing: -.02em;
}

.welcome-sub {
  font-size: .92rem;
  color: var(--muted);
  max-width: 420px;
  line-height: 1.6;
}

/* ---- 回答的 Markdown 渲染 ----
   气泡本身是 white-space: pre-wrap（用户消息走纯文本），
   渲染出来的 HTML 必须重置回 normal，否则标签间的换行会变成大段空白。 */
.bubble .md {
  white-space: normal;
}

.bubble .md > :first-child { margin-top: 0; }
.bubble .md > :last-child { margin-bottom: 0; }

.bubble .md p { margin: 0 0 8px; }
.bubble .md ul,
.bubble .md ol { margin: 0 0 8px; padding-left: 22px; }
.bubble .md li { margin: 2px 0; }

.bubble .md h1,
.bubble .md h2,
.bubble .md h3,
.bubble .md h4 {
  margin: 12px 0 6px;
  font-size: 1rem;
  font-weight: 600;
  line-height: 1.4;
}

.bubble .md code {
  font-family: ui-monospace, Consolas, "Courier New", monospace;
  font-size: 0.86em;
  background: var(--line-soft);
  border-radius: 4px;
  padding: 1px 5px;
}

.bubble .md pre {
  margin: 0 0 8px;
  padding: 10px 12px;
  background: var(--line-soft);
  border-radius: var(--radius-xs);
  overflow-x: auto;
}

.bubble .md pre code {
  background: none;
  padding: 0;
}

.bubble .md table {
  display: block;
  width: 100%;
  overflow-x: auto;
  border-collapse: collapse;
  margin: 0 0 8px;
  font-size: 0.86rem;
}

.bubble .md th,
.bubble .md td {
  border: 1px solid var(--line);
  padding: 5px 8px;
  text-align: left;
}

.bubble .md th { background: var(--line-soft); font-weight: 600; }

.bubble .md blockquote {
  margin: 0 0 8px;
  padding-left: 10px;
  border-left: 3px solid var(--accent-line);
  color: var(--ink-2);
}

.bubble .md a { color: var(--accent); }
.bubble .md hr { border: 0; border-top: 1px solid var(--line); margin: 10px 0; }

/* ---- 空态推荐问题 ---- */
.welcome-asks {
  display: flex;
  flex-wrap: wrap;
  justify-content: center;
  gap: 8px;
  margin-top: 14px;
  max-width: 520px;
}

.welcome-ask {
  padding: 6px 12px;
  font-size: 0.82rem;
  color: var(--ink-2);
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: var(--radius-pill);
  cursor: pointer;
  transition: border-color .15s ease, color .15s ease, background .15s ease;
}

.welcome-ask:hover {
  color: var(--accent);
  border-color: var(--accent-line);
  background: var(--accent-fog);
}

.welcome-login {
  margin-top: 8px;
  padding: 9px 24px;
  border: 0;
  border-radius: 999px;
  background: var(--accent-2);
  color: #fff;
  font-size: .9rem;
  font-weight: 600;
  cursor: pointer;
  transition: box-shadow .18s ease, transform .18s ease;
}

.welcome-login:hover {
  box-shadow: var(--shadow-md);
  transform: translateY(-1px);
}

.message-row {
  display: flex;
  align-items: flex-start;
  gap: 12px;
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
}

.message-row.user {
  justify-content: flex-start;
  flex-direction: row-reverse;
}

.message-row.user .avatar {
  background: var(--accent-soft);
  color: var(--signal);
}

/* 只让「回答」这一侧撑满：用户气泡保持贴合内容的右对齐小气泡，样式不动。
   不加这条的话，.message-row 的 align-items:flex-start 会把 bubble-wrap
   压成贴合内容宽度，气泡再 stretch 也扩不开。 */
.message-row.assistant .bubble-wrap {
  flex: 0 1 820px;
  max-width: min(820px, calc(100% - 44px));
}

.message-row.user .bubble {
  background: var(--accent-2);
  color: var(--on-accent);
  border-color: transparent;
  border-radius: var(--radius) var(--radius) 4px var(--radius);
}

.avatar {
  width: 32px;
  height: 32px;
  border-radius: 50%;
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: 0.8rem;
  font-weight: 700;
  background: var(--nav);
  color: var(--nav-ink);
  flex-shrink: 0;
}

.bubble-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
  /* stretch 而不是 flex-start：flex-start 下气泡是"贴合内容"宽度，
     短段落会缩成窄条、右侧留一大片空。stretch 让气泡撑满 bubble-wrap，
     行宽由 max-width 统一控制（真正决定"用没用满横向空间"的就是这里）。 */
  align-items: stretch;
  max-width: min(680px, calc(100% - 44px));
}

.bubble {
  max-width: 100%;
  padding: 15px 17px;
  border: 1px solid var(--line);
  border-radius: var(--radius) var(--radius) var(--radius) 4px;
  line-height: 1.75;
  color: var(--ink);
  background: var(--card);
  white-space: pre-wrap;
  word-break: break-word;
  box-shadow: var(--shadow-sm);
}

/* ---- 思考面板：头部状态条 + 时间线步骤流 ---- */
.thinking-block {
  width: 100%;
  background: var(--side);
  border: 1px solid var(--accent-line);
  border-radius: var(--radius-xs);
  overflow: hidden;
  transition: border-color 0.2s ease, box-shadow 0.2s ease;
}

.thinking-block:hover {
  border-color: var(--accent-line);
  box-shadow: 0 2px 8px rgba(29, 155, 115, 0.08);
}

/* 头部：呼吸状态点 + 标题 + 步数 + 旋转箭头，整条可点击 */
.thinking-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 9px 14px;
  cursor: pointer;
  user-select: none;
}

.status-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--accent-line);
  flex-shrink: 0;
  position: relative;
}

.status-dot.active {
  background: var(--accent-2);
}

.status-dot.active::after {
  content: '';
  position: absolute;
  inset: -4px;
  border-radius: 50%;
  border: 2px solid rgba(29, 155, 115, 0.45);
  animation: ripple 1.4s ease-out infinite;
}

@keyframes ripple {
  0% { transform: scale(0.5); opacity: 1; }
  100% { transform: scale(1.5); opacity: 0; }
}

.thinking-status {
  font-size: 0.82rem;
  font-weight: 600;
  color: var(--ink-2);
}

.thinking-count {
  font-size: 0.72rem;
  color: var(--faint);
  padding: 1px 8px;
  background: var(--accent-fog);
  border-radius: 999px;
}

.thinking-arrow {
  margin-left: auto;
  font-size: 0.72rem;
  color: var(--faint);
  transition: transform 0.25s ease;
}

.thinking-arrow.open {
  transform: rotate(180deg);
}

/* 思考面板折叠后也要能看出本轮走了网络搜索 */
.thinking-web-tag {
  font-size: 0.7rem;
  color: var(--warn);
  background: var(--warn-soft);
  border: 1px solid var(--warn-line);
  border-radius: var(--radius-pill);
  padding: 0 7px;
}

/* 步骤流：时间线轨道（节点圆点 + 竖向连线） */
.thinking-lines {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 2px 14px 12px 18px;
  animation: panelIn 0.25s ease;
}

@keyframes panelIn {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: translateY(0); }
}

.thinking-line {
  position: relative;
  display: flex;
  gap: 8px;
  align-items: baseline;
  padding-left: 18px;
  animation: panelIn 0.3s ease;
}

/* 节点圆点 */
.thinking-line::before {
  content: '';
  position: absolute;
  left: 2px;
  top: 6px;
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent-2);
  box-shadow: 0 0 0 3px rgba(29, 155, 115, 0.12);
}

/* 步骤间连线（最后一个节点不画） */
.thinking-line:not(:last-child)::after {
  content: '';
  position: absolute;
  left: 5px;
  top: 16px;
  bottom: -10px;
  width: 1px;
  background: linear-gradient(180deg, var(--accent-line), var(--accent-fog));
}

/* 进行中的阶段行：尾部呼吸省略号，暗示"正在干活" */
.thinking-line.pending::before {
  animation: breathe 1.1s ease-in-out infinite;
}

.thinking-line.pending .thinking-detail::after {
  content: '···';
  color: var(--accent);
  font-weight: 700;
  animation: breathe 1.1s ease-in-out infinite;
  margin-left: 2px;
}

@keyframes breathe {
  0%, 100% { opacity: 0.15; }
  50% { opacity: 1; }
}

/* 阶段徽章只表达层级，不再为每个内部步骤分配不同颜色。 */
.thinking-step {
  flex-shrink: 0;
  padding: 1px 9px;
  border-radius: 999px;
  font-size: 0.72rem;
  font-weight: 700;
  white-space: nowrap;
  line-height: 1.5;
  color: var(--accent);
  background: var(--accent-soft);
}

.step-search {
  color: var(--step-search-ink);
  background: var(--step-search-bg);
}

.step-judge {
  color: var(--step-judge-ink);
  background: var(--step-judge-bg);
}

.step-rewrite {
  color: var(--step-rewrite-ink);
  background: var(--step-rewrite-bg);
}

.step-web {
  color: var(--step-web-ink);
  background: var(--step-web-bg);
}

.step-self {
  color: var(--step-self-ink);
  background: var(--step-self-bg);
}

.thinking-detail {
  color: var(--muted);
  font-size: 0.8rem;
  line-height: 1.6;
  word-break: break-word;
}

/* ---- 联网兜底提示：知识库没命中、答案来自网络时必须显式告知 ---- */
.web-notice {
  display: flex;
  align-items: flex-start;
  gap: 8px;
  box-sizing: border-box;   /* 不加则 100% + padding 会撑出父容器（窄屏实测溢出） */
  width: 100%;
  max-width: 100%;
  padding: 9px 12px;
  border: 1px solid var(--warn-line);
  background: var(--warn-soft);
  border-radius: var(--radius-xs);
  font-size: 0.8rem;
  line-height: 1.6;
  color: var(--warn);
}

.web-notice-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  flex-shrink: 0;
  margin-top: 1px;
  border-radius: 50%;
  background: var(--accent-2);
  color: var(--on-accent);
  font-size: 0.7rem;
  font-weight: 700;
}

.web-notice strong {
  font-weight: 600;
}

/* ---- 生成后自评提示（Self-RAG 反思不达标时） ---- */
.selfcheck-box {
  box-sizing: border-box;   /* 同 web-notice：content-box 下 100% 会加出 padding 宽度 */
  max-width: 100%;
  width: 100%;
  border: 1px solid var(--warn-line);
  background: var(--warn-soft);
  border-radius: 10px;
  padding: 10px 14px;
}

.selfcheck-title {
  display: flex;
  align-items: center;
  gap: 6px;
  font-size: 0.85rem;
  font-weight: 600;
  color: var(--warn);
}

.selfcheck-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  border-radius: 50%;
  background: var(--accent-2);
  color: var(--on-accent);
  font-size: 0.7rem;
  font-weight: 700;
}

.selfcheck-detail {
  margin-top: 4px;
  font-size: 0.8rem;
  line-height: 1.65;
  color: var(--warn);
}

/* ---- 来源引用块 ---- */
.sources-box {
  box-sizing: border-box;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--side);
  max-width: 100%;
  width: 100%;
}

.sources-title {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  font-size: 0.82rem;
  color: var(--accent);
  cursor: pointer;
  user-select: none;
}

.sources-list {
  border-top: 1px solid var(--line);
  padding: 6px;
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.source-item {
  background: var(--card);
  border: 1px solid var(--line-soft);
  border-radius: 8px;
  padding: 8px 10px;
}

.source-head {
  display: flex;
  align-items: center;
  justify-content: flex-start;
  gap: 8px;
  font-size: 0.8rem;
  color: var(--ink-2);
}

.source-link {
  color: var(--accent);
  text-decoration: none;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.source-link:hover { text-decoration: underline; }

.source-head strong {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.web-tag {
  flex: none;
  padding: 1px 7px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 0.7rem;
}

.source-head small {
  margin-left: auto;
  color: var(--muted);
  white-space: nowrap;
}

.source-text {
  margin: 6px 0 0;
  font-family: inherit;
  font-size: 0.78rem;
  color: var(--ink-2);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 140px;
  overflow: auto;
  background: var(--line-soft);
  border-radius: 6px;
  padding: 8px;
}

.composer {
  display: flex;
  flex-direction: column;   /* 预览条在上、输入行在下 */
  gap: 9px;
  padding: 14px var(--page-gutter) 20px;
  border-top: 1px solid rgba(221, 232, 227, .8);
  background: rgba(244, 247, 245, .92);
  flex-shrink: 0;
  transition: border-color .18s ease;
}

/* 无框输入：去掉 Element Plus 默认的白底 + 边框 + 内阴影，
   让它属于整条输入区，而不是嵌在条里的一个白色小方块。
   焦点反馈改由输入条顶部分割线变色承担（不然完全没提示）。 */
.composer:focus-within {
  border-top-color: var(--accent-line);
}

/* ---- 待发送图片/附件预览条 ---- */
.pending-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
}

.chip {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 4px 8px;
  background: var(--line-soft);
  border: 1px solid var(--accent-line);
  border-radius: 8px;
  font-size: 0.78rem;
  color: var(--ink-2);
  max-width: 260px;
}

.chip-thumb {
  width: 28px;
  height: 28px;
  border-radius: 6px;
  object-fit: cover;
  flex-shrink: 0;
}

.chip-name {
  display: inline-flex;
  align-items: center;
  gap: 5px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.chip-loading {
  color: var(--warn);
  flex-shrink: 0;
}

.chip-error {
  color: var(--danger);
  flex-shrink: 0;
}

.chip-x {
  cursor: pointer;
  color: var(--faint);
  font-weight: 700;
  padding: 0 2px;
  flex-shrink: 0;
}

.chip-x:hover {
  color: var(--ink-2);
}

/* ---- 输入行：工具按钮 + 文本框 + 发送 ---- */
.input-row {
  display: flex;
  gap: 8px;
  align-items: center;
  width: 100%;
  max-width: var(--content-max);
  margin: 0 auto;
  padding: 7px 8px 7px 12px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--shadow-sm);
}

.tool-btns {
  display: flex;
  gap: 2px;
  flex-shrink: 0;   /* 窄屏不给压缩，否则两个按钮会被挤变形 */
  padding-bottom: 0;
}

.tool-btn {
  width: 34px;
  height: 34px;
  display: flex;
  align-items: center;
  justify-content: center;
  border: 1px solid transparent;
  border-radius: var(--radius-xs);
  background: transparent;
  cursor: pointer;
  font-size: 1.05rem;
  color: var(--muted);
  line-height: 1;
}

.tool-btn:hover {
  background: var(--accent-fog);
  border-color: var(--accent-line);
}

.composer :deep(.el-textarea) {
  flex: 1;
  min-width: 0;     /* flex 子项默认压不到内容最小宽度以下，显式放开以允许输入框收缩 */
}

.composer :deep(.el-textarea__inner) {
  min-height: 52px;
  padding: 10px 4px;
  border: none;
  border-radius: 0;
  background: transparent;
  box-shadow: none;
  font-size: 0.98rem;
  line-height: 1.6;
}

/* 连焦点态也要按住：EP 默认会给 :focus 加一圈内阴影，不清掉又会冒出一个框 */
.composer :deep(.el-textarea__inner:focus) {
  border: none;
  background: transparent;
  box-shadow: none;
}

.composer :deep(.el-button) {
  min-width: 76px;
  min-height: 38px;
  border-radius: var(--radius-sm);
  font-weight: 600;
}

/* ---- 用户气泡里的图片与附件 ---- */
.user-img {
  display: block;
  width: 200px;
  height: 150px;
  max-width: 100%;
  border-radius: var(--radius-xs);
  margin-bottom: 6px;
  cursor: zoom-in;   /* 点击可放大（el-image 的 preview-src-list） */
}

.user-video {
  display: block;
  width: min(420px, 100%);
  margin: 8px 0;
  border-radius: var(--radius-xs);
}

.user-atts {
  font-size: 0.78rem;
  opacity: 0.85;
  margin-top: 4px;
}

/* ---- clarify 反问气泡：同一色系虚线，只与正式回答区分层级 ---- */
.bubble.clarify {
  background: var(--warn-soft);
  border: 1px dashed var(--accent-line);
  color: var(--warn);
}

/* ---- 失败/中断气泡：红色系，和正常回答区分 ---- */
.bubble.msg-error {
  background: var(--danger-soft);
  border: 1px solid var(--danger-line);
  color: var(--danger-2);
}

/* ---- 停止生成按钮 ---- */
.stop-btn {
  flex-shrink: 0;
}

.stop-icon {
  margin-right: 4px;
}

/* ---- clarify 附带的知识库线索块 ---- */
.related-box {
  width: 100%;
  max-width: 100%;
  border: 1px solid var(--line);
  border-radius: 10px;
  background: var(--side);
}

.related-title {
  padding: 8px 12px;
  font-size: 0.8rem;
  font-weight: 600;
  color: var(--warn);
}

.related-item {
  border-top: 1px dashed var(--line);
  padding: 8px 12px;
}

.related-item strong {
  font-size: 0.8rem;
  color: var(--warn);
}

.related-text {
  margin: 4px 0 0;
  font-family: inherit;
  font-size: 0.78rem;
  color: var(--warn);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 120px;
  overflow: auto;
}

/* ---- 重新生成 ---- */
.msg-actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 4px 12px;
  width: 100%;
}

.user-actions {
  justify-content: flex-end;
}

.act-btn {
  font-size: 0.78rem;
  color: var(--muted);
  cursor: pointer;
  user-select: none;
}

.act-btn:hover {
  color: var(--accent-2);
}

/* 已选中的评价：底色 + 主色，一眼看出我评过 */
.act-btn.on {
  color: var(--accent);
  font-weight: 600;
  background: var(--accent-soft);
  border-radius: var(--radius-xs);
  padding: 1px 6px;
}

.act-btn.danger:hover {
  color: var(--danger);
}

.act-sep {
  width: 1px;
  height: 12px;
  background: var(--line);
}

.act-time {
  margin-left: auto;
  font-size: 0.72rem;
  color: var(--faint);
  font-variant-numeric: tabular-nums;
}

@media (max-width: 1024px) {
  .chat-header {
    padding-left: 56px;   /* 给菜单按钮让位 */
  }

  .bubble-wrap {
    max-width: 88%;
  }

  /* 窄屏输入区：内边距收窄、文本框加高，否则提示文案会折成三行被裁掉 */
  .composer {
    padding: 10px 12px 14px;
  }

  .composer :deep(.el-textarea__inner) {
    min-height: 76px;
    padding: 10px 2px;
  }

}
</style>

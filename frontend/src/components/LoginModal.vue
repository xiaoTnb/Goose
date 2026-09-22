<template>
  <Teleport to="body">
    <Transition name="fade">
      <div
        v-if="visible" class="mask"
        @click.self="close" @keydown.esc="close" @keydown.tab="trapTab"
      >
        <Transition name="pop" appear>
          <div ref="modalBox" class="modal" role="dialog" aria-modal="true" aria-label="登录 / 注册 / 修改密码">
            <!-- 左：品牌侧（渐变 + 呼吸光斑，纯装饰） -->
            <aside class="brand">
              <span class="orb o1"></span>
              <span class="orb o2"></span>
              <span class="orb o3"></span>
              <div class="brand-inner">
                <p class="brand-kicker">geoAgent</p>
                <h3 class="brand-title">{{ brandTitle }}</h3>
                <p class="brand-desc">{{ brandDesc }}</p>
                <ul class="brand-points">
                  <li>问答免登录，随时提问</li>
                  <li>登录后可投稿资料、跟踪审核</li>
                  <li>管理员解锁知识库与数据看板</li>
                </ul>
              </div>
            </aside>

            <!-- 右：表单侧 -->
            <section class="panel">
              <button class="close" title="关闭" aria-label="关闭弹窗" @click="close">×</button>

              <div class="tabs" :style="{ '--tab-count': tabs.length }">
                <span class="tab-slider" :style="{ transform: `translateX(${tabIndex * 100}%)` }"></span>
                <button
                  v-for="t in tabs" :key="t.key"
                  class="tab" :class="{ on: tab === t.key }"
                  @click="switchTab(t.key)"
                >{{ t.label }}</button>
              </div>

              <Transition name="swap" mode="out-in">
                <!-- 登录 / 注册 -->
                <div v-if="tab !== 'password'" key="auth" class="form">
                  <label class="field">
                    <span class="field-label">用户名</span>
                    <el-input
                      v-model="username" size="large" :prefix-icon="User"
                      placeholder="3-32 位，中文 / 字母 / 数字 / 下划线"
                      @keyup.enter="submit"
                    />
                  </label>
                  <label class="field">
                    <span class="field-label">密码</span>
                    <el-input
                      v-model="password" type="password" show-password size="large" :prefix-icon="Lock"
                      :placeholder="tab === 'register' ? '至少 6 位' : '请输入密码'"
                      @keyup.enter="submit"
                    />
                  </label>
                  <label v-if="tab === 'register'" class="field">
                    <span class="field-label">确认密码</span>
                    <el-input
                      v-model="confirmPassword" type="password" show-password size="large" :prefix-icon="Lock"
                      placeholder="再输入一次密码" @keyup.enter="submit"
                    />
                  </label>

                  <Transition name="swap">
                    <p v-if="tab === 'register'" class="hint" key="hint">
                      首个注册的用户自动成为管理员，其余为普通用户。
                    </p>
                  </Transition>

                  <p v-if="error" class="error">{{ error }}</p>

                  <button class="cta" :class="{ loading }" :disabled="loading" @click="submit">
                    <span v-if="!loading">{{ tab === 'login' ? '登录' : '注册并登录' }}</span>
                    <span v-else class="cta-dots"><i></i><i></i><i></i></span>
                  </button>
                </div>

                <!-- 修改密码 -->
                <div v-else key="pwd" class="form">
                  <label class="field">
                    <span class="field-label">旧密码</span>
                    <el-input v-model="oldPassword" type="password" show-password size="large" :prefix-icon="Lock" />
                  </label>
                  <label class="field">
                    <span class="field-label">新密码</span>
                    <el-input
                      v-model="newPassword" type="password" show-password size="large" :prefix-icon="Lock"
                      placeholder="至少 6 位"
                    />
                  </label>
                  <label class="field">
                    <span class="field-label">确认新密码</span>
                    <el-input v-model="confirmNewPassword" type="password" show-password size="large" :prefix-icon="Lock" />
                  </label>
                  <p v-if="error" class="error">{{ error }}</p>
                  <button class="cta" :class="{ loading }" :disabled="loading" @click="submitPassword">
                    <span v-if="!loading">修改密码</span>
                    <span v-else class="cta-dots"><i></i><i></i><i></i></span>
                  </button>
                </div>
              </Transition>
            </section>
          </div>
        </Transition>
      </div>
    </Transition>
  </Teleport>
</template>

<script setup>
// 账号弹窗：登录 / 注册 / 修改密码三合一（对话免登录；登录解锁投稿与数据看板）。
// 交互契约与旧版一致：v-model:visible + @logged-in，chat.vue 侧不用改。
import { ref, computed, watch, nextTick } from 'vue'
import { ElMessage } from 'element-plus'
import { User, Lock } from '@element-plus/icons-vue'
import { login, register, changePassword, authState } from '../api/auth.js'

const props = defineProps({
  visible: Boolean,
  initialTab: { type: String, default: 'login' },   // login | register | password
})
const emit = defineEmits(['update:visible', 'logged-in'])

const tab = ref('login')
const username = ref('')
const password = ref('')
const confirmPassword = ref('')
const oldPassword = ref('')
const newPassword = ref('')
const confirmNewPassword = ref('')
const error = ref('')
const loading = ref(false)

const tabs = computed(() => {
  const base = [
    { key: 'login', label: '登录' },
    { key: 'register', label: '注册' },
  ]
  if (authState.user) base.push({ key: 'password', label: '修改密码' })
  return base
})
const tabIndex = computed(() => Math.max(0, tabs.value.findIndex((t) => t.key === tab.value)))

const brandTitle = computed(() => ({
  login: '欢迎回来',
  register: '创建账号',
  password: '更新密码',
}[tab.value] || '账号'))

const brandDesc = computed(() => ({
  login: '登录后可以投稿资料、跟踪审核进度，管理员还能进入知识库与数据看板。',
  register: '注册即刻登录，随时管理你的投稿。',
  password: '定期更换密码更安全；修改后旧登录状态仍会在有效期内保留。',
}[tab.value] || ''))

const reset = () => {
  tab.value = props.initialTab === 'password' && !authState.user ? 'login' : props.initialTab
  username.value = ''
  password.value = ''
  confirmPassword.value = ''
  oldPassword.value = ''
  newPassword.value = ''
  confirmNewPassword.value = ''
  error.value = ''
  loading.value = false
}

watch(() => props.visible, (v) => {
  if (!v) return
  reset()
  // 打开即聚焦第一个输入框，Tab 焦点圈定在弹窗内（简易焦点陷阱）
  nextTick(() => modalBox.value?.querySelector('input')?.focus())
})

const modalBox = ref(null)

const trapTab = (e) => {
  const nodes = modalBox.value?.querySelectorAll('button, input, [tabindex]:not([tabindex="-1"])') || []
  const focusable = [...nodes].filter((n) => !n.disabled && n.offsetParent !== null)
  if (focusable.length < 2) return
  const first = focusable[0]
  const last = focusable[focusable.length - 1]
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
}

const switchTab = (k) => {
  tab.value = k
  error.value = ''
}

const close = () => emit('update:visible', false)

const USERNAME_RE = /^[\u4e00-\u9fffA-Za-z0-9_]+$/

const submit = async () => {
  if (loading.value) return
  error.value = ''
  const u = username.value.trim()
  const p = password.value
  if (u.length < 3 || u.length > 32) { error.value = '用户名需 3-32 个字符'; return }
  if (!USERNAME_RE.test(u)) { error.value = '用户名只能包含中文、字母、数字、下划线'; return }
  if (p.length < 6) { error.value = '密码至少 6 位'; return }
  if (tab.value === 'register' && p !== confirmPassword.value) {
    error.value = '两次输入的密码不一致'
    return
  }
  loading.value = true
  try {
    const user = tab.value === 'login' ? await login(u, p) : await register(u, p)
    emit('logged-in', user)
    emit('update:visible', false)
  } catch (e) {
    error.value = e.message || '操作失败，请重试'
  } finally {
    loading.value = false
  }
}

const submitPassword = async () => {
  if (loading.value) return
  error.value = ''
  if (!oldPassword.value) { error.value = '请输入旧密码'; return }
  if (newPassword.value.length < 6) { error.value = '新密码至少 6 位'; return }
  if (newPassword.value !== confirmNewPassword.value) { error.value = '两次输入的新密码不一致'; return }
  loading.value = true
  try {
    await changePassword(oldPassword.value, newPassword.value)
    ElMessage.success('密码已修改')
    emit('update:visible', false)
  } catch (e) {
    error.value = e.message || '修改失败，请重试'
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
/* ---- 遮罩与容器 ---- */
.mask {
  position: fixed;
  inset: 0;
  z-index: 3000;
  display: grid;
  place-items: center;
  padding: 24px;
  background: rgba(15, 23, 42, .38);
  backdrop-filter: blur(3px);
}

.modal {
  display: grid;
  grid-template-columns: 300px minmax(0, 380px);
  width: 100%;
  max-width: 700px;
  border-radius: 20px;
  overflow: hidden;
  background: var(--card);
  box-shadow: 0 30px 70px -20px rgba(15, 23, 42, .45);
}

/* 窄屏：品牌侧是装饰，直接让位给表单 */
@media (max-width: 720px) {
  .modal {
    grid-template-columns: minmax(0, 1fr);
    max-width: 420px;
  }

  .brand {
    display: none;
  }

  .panel {
    padding: 24px 20px 26px;
  }
}

/* ---- 左：品牌侧 ---- */
.brand {
  position: relative;
  padding: 34px 28px;
  overflow: hidden;
  color: #e7f4f0;
  background: linear-gradient(155deg, #0c3b36 0%, #0f766e 52%, #14b8a6 100%);
}

.orb {
  position: absolute;
  border-radius: 50%;
  filter: blur(2px);
  opacity: .5;
  animation: float 9s ease-in-out infinite;
}

.o1 {
  width: 150px; height: 150px;
  top: -40px; right: -46px;
  background: radial-gradient(circle at 30% 30%, rgba(94, 234, 212, .95), transparent 68%);
}

.o2 {
  width: 110px; height: 110px;
  bottom: 34px; left: -34px;
  background: radial-gradient(circle at 40% 40%, rgba(45, 212, 191, .8), transparent 70%);
  animation-delay: -3s;
}

.o3 {
  width: 70px; height: 70px;
  bottom: -18px; right: 28px;
  background: radial-gradient(circle at 50% 50%, rgba(153, 246, 228, .8), transparent 70%);
  animation-delay: -6s;
}

@keyframes float {
  0%, 100% { transform: translate3d(0, 0, 0) scale(1); }
  50% { transform: translate3d(-6px, 10px, 0) scale(1.06); }
}

.brand-inner {
  position: relative;
  z-index: 1;
  display: flex;
  flex-direction: column;
  height: 100%;
}

.brand-kicker {
  margin: 0 0 20px;
  font-size: .72rem;
  letter-spacing: .22em;
  text-transform: uppercase;
  opacity: .7;
}

.brand-title {
  margin: 0;
  font-size: 1.5rem;
  font-weight: 650;
  letter-spacing: -.01em;
  color: var(--on-accent);
}

.brand-desc {
  margin: 12px 0 0;
  font-size: .82rem;
  line-height: 1.75;
  opacity: .85;
}

.brand-points {
  margin: auto 0 0;
  padding: 0;
  list-style: none;
  display: flex;
  flex-direction: column;
  gap: 9px;
  font-size: .78rem;
  opacity: .9;
}

.brand-points li {
  position: relative;
  padding-left: 16px;
}

.brand-points li::before {
  content: '';
  position: absolute;
  left: 0;
  top: 6px;
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: rgba(153, 246, 228, .9);
}

/* ---- 右：表单侧 ---- */
.panel {
  position: relative;
  display: flex;
  flex-direction: column;
  padding: 30px 30px 32px;
}

.close {
  position: absolute;
  top: 14px;
  right: 16px;
  width: 28px;
  height: 28px;
  border: 0;
  border-radius: 8px;
  background: transparent;
  color: var(--faint);
  font-size: 1.15rem;
  line-height: 1;
  cursor: pointer;
  transition: .15s;
}

.close:hover {
  background: var(--line-soft);
  color: var(--ink);
}

/* 分段控件 + 滑动指示条 */
.tabs {
  position: relative;
  display: grid;
  grid-template-columns: repeat(var(--tab-count), 1fr);
  margin: 26px 0 22px;
  padding: 3px;
  border-radius: 11px;
  background: var(--line-soft);
}

.tab-slider {
  position: absolute;
  top: 3px;
  left: 3px;
  width: calc((100% - 6px) / var(--tab-count));
  height: calc(100% - 6px);
  border-radius: 9px;
  background: var(--card);
  box-shadow: var(--shadow-sm);
  transition: transform .28s cubic-bezier(.34, 1.3, .64, 1);
}

.tab {
  position: relative;
  z-index: 1;
  padding: 8px 0;
  border: 0;
  background: transparent;
  font-size: .86rem;
  color: var(--muted);
  cursor: pointer;
  transition: color .2s;
}

.tab.on {
  color: var(--ink);
  font-weight: 600;
}

/* 表单 */
.form {
  display: flex;
  flex-direction: column;
  gap: 14px;
  flex: 1;
}

.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.field-label {
  font-size: .8rem;
  color: var(--ink-2);
}

.hint {
  margin: 0;
  font-size: .76rem;
  color: var(--faint);
}

.error {
  margin: 0;
  font-size: .78rem;
  color: var(--danger);
}

.cta {
  margin-top: auto;
  padding: 12px 0;
  border: 0;
  border-radius: 11px;
  background: linear-gradient(135deg, var(--accent-2), #14b8a6);
  color: var(--on-accent);
  font-size: .92rem;
  font-weight: 600;
  cursor: pointer;
  transition: transform .16s, box-shadow .16s, filter .16s;
  box-shadow: 0 8px 20px -10px rgba(29, 155, 115, .8);
}

.cta:hover:not(:disabled) {
  transform: translateY(-1px);
  filter: brightness(1.05);
}

.cta:active:not(:disabled) {
  transform: translateY(0);
}

.cta:disabled {
  cursor: progress;
  opacity: .85;
}

.cta-dots {
  display: inline-flex;
  gap: 4px;
}

.cta-dots i {
  width: 5px;
  height: 5px;
  border-radius: 50%;
  background: var(--on-accent);
  animation: blink 1s infinite ease-in-out;
}

.cta-dots i:nth-child(2) { animation-delay: .16s; }
.cta-dots i:nth-child(3) { animation-delay: .32s; }

@keyframes blink {
  0%, 80%, 100% { opacity: .3; transform: scale(.8); }
  40% { opacity: 1; transform: scale(1); }
}

/* ---- 动效 ---- */
.fade-enter-active,
.fade-leave-active { transition: opacity .2s ease; }
.fade-enter-from,
.fade-leave-to { opacity: 0; }

.pop-enter-active { transition: transform .3s cubic-bezier(.34, 1.3, .64, 1), opacity .3s ease; }
.pop-leave-active { transition: transform .18s ease, opacity .18s ease; }
.pop-enter-from { transform: translateY(14px) scale(.97); opacity: 0; }
.pop-leave-to { transform: translateY(8px) scale(.98); opacity: 0; }

.swap-enter-active,
.swap-leave-active { transition: opacity .18s ease, transform .18s ease; }
.swap-enter-from { opacity: 0; transform: translateY(6px); }
.swap-leave-to { opacity: 0; transform: translateY(-6px); }
</style>

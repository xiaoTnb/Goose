<template>
  <div class="users-view">
    <PageHeader
      title="用户管理"
      sub="禁用会立即生效：该账号无法登录，已发出的登录票也会一并失效。"
    >
      <button class="ghost-btn" :disabled="loading" @click="load">刷新</button>
    </PageHeader>

    <!-- 概览 -->
    <div class="stat-strip">
      <div class="stat">
        <span class="stat-num">{{ users.length }}</span>
        <span class="stat-label">全部账号</span>
      </div>
      <div class="stat">
        <span class="stat-num">{{ adminCount }}</span>
        <span class="stat-label">管理员</span>
      </div>
      <div class="stat">
        <span class="stat-num">{{ activeCount }}</span>
        <span class="stat-label">正常使用</span>
      </div>
      <div class="stat" :class="{ alert: disabledCount > 0 }">
        <span class="stat-num">{{ disabledCount }}</span>
        <span class="stat-label">已禁用</span>
      </div>
    </div>

    <el-empty v-if="!users.length && !loading" description="还没有注册用户" :image-size="76" />

    <div v-else class="user-list" v-loading="loading">
      <div v-for="u in users" :key="u.id" class="user-row" :class="{ disabled: !u.is_active }">
        <span class="avatar" :class="{ admin: u.role === 'admin' }">{{ u.username.slice(0, 1).toUpperCase() }}</span>

        <div class="user-file">
          <span class="user-name">
            {{ u.username }}
            <span v-if="u.id === authState.user?.id" class="self-tag">我</span>
          </span>
          <span class="user-meta">#{{ u.id }} · 注册于 {{ shortTime(u.created_at) }}</span>
        </div>

        <StatusPill
          :text="u.role === 'admin' ? '管理员' : '普通用户'"
          :tone="u.role === 'admin' ? 'admin' : 'muted'"
        />

        <StatusPill :text="u.is_active ? '正常' : '已禁用'" :tone="u.is_active ? 'ok' : 'danger'" />

        <div class="user-ops">
          <button
            v-if="u.id !== authState.user?.id"
            class="op" :disabled="busyId === u.id"
            @click="toggleRole(u)"
          >{{ u.role === 'admin' ? '降为普通用户' : '升为管理员' }}</button>
          <button class="op" :disabled="busyId === u.id" @click="resetPassword(u)">重置密码</button>
          <button
            class="op"
            :class="u.is_active ? 'danger' : 'primary'"
            :disabled="busyId === u.id || u.id === authState.user?.id"
            :title="u.id === authState.user?.id ? '不能禁用自己' : ''"
            @click="toggleActive(u)"
          >{{ u.is_active ? '禁用' : '启用' }}</button>
        </div>
      </div>
    </div>
  </div>
</template>

<script setup>
// 用户管理 — admin 专属。列表 / 改角色 / 重置密码 / 启用禁用。
// 防线：不能禁用或降级最后一个启用的管理员，也不能禁用当前登录的自己。
import { ref, computed, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '../components/PageHeader.vue'
import StatusPill from '../components/StatusPill.vue'
import { authState, fetchUsers, setUserRole, setUserStatus, resetUserPassword } from '../api/auth.js'

const users = ref([])
const loading = ref(false)
const busyId = ref(null)

const adminCount = computed(() => users.value.filter((u) => u.role === 'admin').length)
const activeCount = computed(() => users.value.filter((u) => u.is_active).length)
const disabledCount = computed(() => users.value.filter((u) => !u.is_active).length)

const shortTime = (t) => (t || '').replace('T', ' ').slice(0, 16)

const load = async () => {
  loading.value = true
  try {
    users.value = await fetchUsers()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

const toggleRole = async (u) => {
  const next = u.role === 'admin' ? 'user' : 'admin'
  const label = next === 'admin' ? '升为管理员' : '降为普通用户'
  try {
    await ElMessageBox.confirm(`确定将「${u.username}」${label}？`, '确认操作', {
      confirmButtonText: '确定', cancelButtonText: '取消', type: 'warning',
    })
  } catch { return }
  busyId.value = u.id
  try {
    await setUserRole(u.id, next)
    u.role = next
    ElMessage.success(`已将「${u.username}」${label}`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busyId.value = null
  }
}

const toggleActive = async (u) => {
  const next = !u.is_active
  if (!next) {
    try {
      await ElMessageBox.confirm(
        `禁用「${u.username}」后，该账号立刻无法登录，正在使用的登录票也会失效。确定禁用？`,
        '禁用账号', { confirmButtonText: '禁用', cancelButtonText: '取消', type: 'warning' },
      )
    } catch { return }
  }
  busyId.value = u.id
  try {
    await setUserStatus(u.id, next)
    u.is_active = next
    ElMessage.success(next ? `已启用「${u.username}」` : `已禁用「${u.username}」`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busyId.value = null
  }
}

const resetPassword = async (u) => {
  let newPwd
  try {
    const { value } = await ElMessageBox.prompt(`为「${u.username}」设置新密码（至少 6 位）`, '重置密码', {
      confirmButtonText: '重置', cancelButtonText: '取消',
      inputPattern: /^.{6,64}$/, inputErrorMessage: '密码至少 6 位', inputType: 'password',
    })
    newPwd = value
  } catch { return }
  try {
    await resetUserPassword(u.id, newPwd)
    ElMessage.success(`已重置「${u.username}」的密码，请转告新密码`)
  } catch (e) {
    ElMessage.error(e.message)
  }
}

onMounted(load)
</script>

<style scoped>
/* 页头/按钮/徽章样式在 PageHeader.vue / StatusPill.vue / styles/admin.css */
.users-view {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  height: 100%;
  padding: 26px 34px 40px;
  box-sizing: border-box;
  overflow-y: auto;
  background: var(--bg);
}

/* ---- 概览 ---- */
.stat-strip {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--sp-3);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: var(--sp-1);
  padding: var(--sp-4) 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--card);
  box-shadow: var(--shadow-sm);
}

.stat.alert {
  border-color: var(--danger-line);
  background: linear-gradient(180deg, var(--danger-soft), var(--card));
}

.stat-num {
  font-size: 1.6rem;
  font-weight: 650;
  letter-spacing: -.02em;
  color: var(--ink);
  line-height: 1;
}

.stat.alert .stat-num {
  color: var(--danger);
}

.stat-label {
  font-size: .78rem;
  color: var(--muted);
}

/* ---- 列表 ---- */
.user-list {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.user-row {
  display: grid;
  grid-template-columns: 40px minmax(0, 2.2fr) 104px 84px minmax(260px, auto);
  align-items: center;
  gap: 14px;
  padding: 13px 18px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--shadow-sm);
  transition: box-shadow .18s;
}

.user-row:hover {
  box-shadow: var(--shadow);
}

.user-row.disabled {
  background: var(--side);
}

.user-row.disabled .user-name,
.user-row.disabled .avatar {
  opacity: .5;
}

.avatar {
  display: grid;
  place-items: center;
  width: 38px;
  height: 38px;
  border-radius: var(--radius-md);
  background: var(--line-soft);
  color: var(--muted);
  font-size: .92rem;
  font-weight: 650;
}

.avatar.admin {
  background: var(--accent-soft);
  color: var(--accent);
}

.user-file {
  min-width: 0;
}

.user-name {
  display: flex;
  align-items: center;
  gap: 7px;
  font-size: .92rem;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.self-tag {
  padding: 1px 7px;
  border-radius: var(--radius-xs);
  background: var(--line-soft);
  color: var(--faint);
  font-size: .68rem;
  font-weight: 500;
}

.user-meta {
  display: block;
  margin-top: 3px;
  font-size: .75rem;
  color: var(--faint);
}

.user-ops {
  display: flex;
  justify-content: flex-end;
  flex-wrap: wrap;
  gap: var(--sp-1);
}

/* ---- 窄屏：固定列网格降为两行自适应 ---- */
@media (max-width: 1024px) {
  .users-view {
    padding: var(--sp-4) var(--sp-4) var(--sp-6);
  }

  .user-row {
    grid-template-columns: 40px minmax(0, 1fr);
    row-gap: var(--sp-2);
  }

  .user-ops {
    grid-column: 1 / -1;
    justify-content: flex-start;
  }
}
</style>

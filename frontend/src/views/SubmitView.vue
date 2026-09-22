<template>
  <div class="submit-view">
    <PageHeader
      title="资料投稿"
      sub="把你手上有用的资料传上来，管理员审核通过后会进入知识库，全站问答就能用上。"
    >
      <button class="ghost-btn" :disabled="loading" @click="load">刷新状态</button>
    </PageHeader>

    <!-- 三步说明：让"投了之后会怎样"完全透明，不留黑盒 -->
    <ol class="steps">
      <li class="step">
        <span class="step-no">1</span>
        <div>
          <p class="step-title">上传资料</p>
          <p class="step-desc">支持 md / txt / docx / pdf，单个不超过 10MB。</p>
        </div>
      </li>
      <li class="step">
        <span class="step-no">2</span>
        <div>
          <p class="step-title">管理员审核</p>
          <p class="step-desc">此阶段资料只做登记，<b>不会</b>进入检索库。</p>
        </div>
      </li>
      <li class="step">
        <span class="step-no">3</span>
        <div>
          <p class="step-title">分块入库</p>
          <p class="step-desc">通过后自动解析 → 分块 → 向量化，问答即可引用。</p>
        </div>
      </li>
    </ol>

    <UploadDrop
      :busy="uploading"
      busy-text="正在上传…"
      hint="投递后状态会出现在下方「我的投稿」，随时可查"
      @file="onSubmit"
    />

    <section class="mine">
      <div class="mine-head">
        <h3>我的投稿</h3>
        <span class="mine-count">{{ docs.length }} 份</span>
      </div>

      <el-empty
        v-if="!docs.length && !loading"
        description="还没有投稿记录，拖一个文件到上面的区域试试"
        :image-size="76"
      />

      <div v-else class="mine-list" v-loading="loading">
        <div v-for="d in docs" :key="d.id" class="mine-row">
          <div class="mine-file">
            <span class="mine-name" :title="d.filename">{{ d.filename }}</span>
            <span class="mine-meta">{{ shortTime(d.created_at) }}</span>
          </div>
          <StatusPill :text="STATE[d.state]?.text || d.state" :tone="STATE[d.state]?.cls" />
          <span class="mine-chunks">
            <template v-if="d.ingested">{{ d.chunk_count }} 块</template>
            <template v-else>—</template>
          </span>
          <div class="mine-ops">
            <button
              v-if="d.state === 'pending'"
              class="op danger"
              @click="withdraw(d)"
            >撤回</button>
            <span v-else class="op-hint">{{ STATE[d.state]?.hint }}</span>
          </div>
        </div>
      </div>
    </section>
  </div>
</template>

<script setup>
// 资料投稿 — M8。普通用户入口：投递 + 跟踪自己投稿的审核/入库状态。
// 投稿永远是「待审核」，不会因为域级免审策略而直接入库（UGC 必须先过审）。
import { ref, onMounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import UploadDrop from '../components/UploadDrop.vue'
import PageHeader from '../components/PageHeader.vue'
import StatusPill from '../components/StatusPill.vue'
import { submitDoc, fetchMyDocs, withdrawDoc } from '../api/docs.js'

const docs = ref([])
const loading = ref(false)
const uploading = ref(false)

const STATE = {
  pending: { text: '待审核', cls: 'warn', hint: '等待管理员处理' },
  pending_ingest: { text: '待入库', cls: 'warn', hint: '审核已通过，正在入库' },
  live: { text: '已入库', cls: 'ok', hint: '问答已可引用' },
  hidden: { text: '已入库', cls: 'ok', hint: '问答已可引用' },
  rejected: { text: '未通过', cls: 'danger', hint: '管理员未采纳，可联系管理员了解原因' },
}

const shortTime = (t) => (t || '').replace('T', ' ').slice(0, 16)

const load = async () => {
  loading.value = true
  try {
    const r = await fetchMyDocs()
    docs.value = r.documents || []
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

const onSubmit = async (file) => {
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    form.append('domain', 'goose')      // 目前只开放鹅养殖域给用户投稿
    const doc = await submitDoc(form)
    ElMessage.success(`「${doc.filename}」已投递，等待管理员审核`)
    await load()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    uploading.value = false
  }
}

const withdraw = async (row) => {
  try {
    await ElMessageBox.confirm(
      `撤回「${row.filename}」后文件会被删除，需要重新投递。确定撤回？`,
      '撤回投稿', { confirmButtonText: '撤回', cancelButtonText: '再想想', type: 'warning' },
    )
  } catch { return }
  try {
    await withdrawDoc(row.id)
    ElMessage.success('已撤回')
    await load()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

onMounted(load)
</script>

<style scoped>
/* 页头/按钮/徽章样式在 PageHeader.vue / StatusPill.vue / styles/admin.css */
.submit-view {
  display: flex;
  flex-direction: column;
  gap: 18px;
  height: 100%;
  padding: 26px 34px 40px;
  box-sizing: border-box;
  overflow-y: auto;
  background: var(--bg);
}

/* ---- 三步说明 ---- */
.steps {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: var(--sp-3);
  margin: 0;
  padding: 0;
  list-style: none;
}

.step {
  display: flex;
  gap: var(--sp-3);
  padding: var(--sp-4) 18px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--card);
  box-shadow: var(--shadow-sm);
}

.step-no {
  display: grid;
  place-items: center;
  flex: 0 0 auto;
  width: 24px;
  height: 24px;
  border-radius: 50%;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: .78rem;
  font-weight: 700;
}

.step-title {
  margin: 2px 0 0;
  font-size: .88rem;
  font-weight: 600;
  color: var(--ink);
}

.step-desc {
  margin: 4px 0 0;
  font-size: .78rem;
  line-height: 1.6;
  color: var(--muted);
}

.step-desc b {
  color: var(--ink-2);
}

/* ---- 我的投稿 ---- */
.mine-head {
  display: flex;
  align-items: baseline;
  gap: var(--sp-2);
  margin-bottom: 10px;
}

.mine-head h3 {
  margin: 0;
  font-size: 1.02rem;
  font-weight: 650;
  color: var(--ink);
}

.mine-count {
  font-size: .78rem;
  color: var(--faint);
}

.mine-list {
  display: flex;
  flex-direction: column;
  gap: var(--sp-2);
}

.mine-row {
  display: grid;
  grid-template-columns: minmax(0, 2.2fr) 96px 80px minmax(150px, auto);
  align-items: center;
  gap: 14px;
  padding: 13px 18px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--shadow-sm);
}

.mine-file {
  min-width: 0;
}

.mine-name {
  display: block;
  font-size: var(--fs-md);
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.mine-meta {
  display: block;
  margin-top: 3px;
  font-size: .75rem;
  color: var(--faint);
}

.mine-chunks {
  font-size: .82rem;
  color: var(--ink-2);
}

.mine-ops {
  display: flex;
  justify-content: flex-end;
}

.op-hint {
  font-size: .75rem;
  color: var(--faint);
}

/* ---- 窄屏：固定列网格降为两列 ---- */
@media (max-width: 1024px) {
  .submit-view {
    padding: var(--sp-4) var(--sp-4) var(--sp-6);
  }

  .mine-row {
    grid-template-columns: minmax(0, 1fr) 96px;
    row-gap: var(--sp-2);
  }

  .mine-ops {
    grid-column: 1 / -1;
    justify-content: flex-start;
  }
}
</style>

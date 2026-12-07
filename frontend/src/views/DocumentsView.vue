<template>
  <div class="workspace-view docs-view">
    <!-- ===== 页头 ===== -->
    <PageHeader
      title="知识库管理"
      sub="上传的资料不会直接进检索库——按下面的策略决定是否先过审，通过后才解析分块向量化。"
    >
      <div class="seg">
        <button
          v-for="d in domains" :key="d.key"
          class="seg-btn" :class="{ on: domain === d.key }"
          @click="switchDomain(d.key)"
        >{{ d.label }}</button>
      </div>
      <el-select v-model="statusFilter" size="default" class="status-select" @change="loadDocs">
        <el-option label="全部状态" value="" />
        <el-option label="待审核" value="pending" />
        <el-option label="已通过" value="approved" />
        <el-option label="已拒绝" value="rejected" />
      </el-select>
    </PageHeader>

    <!-- ===== 域级策略：上传要不要审核（维度一）===== -->
    <section class="policy" :class="{ off: !policy.need_review }">
      <div class="policy-idx">策略</div>
      <div class="policy-text">
        <p class="policy-title">
          上传需人工审核
          <StatusPill
            :text="policy.need_review ? '已开启' : '免审直入'"
            :tone="policy.need_review ? 'warn' : 'ok'"
          />
        </p>
        <p class="policy-desc">
          <template v-if="policy.need_review">
            上传/投稿只做登记与落盘，<b>向量库里不会有任何块</b>；你点「通过并入库」时才真正解析 → 分块 → 向量化。
          </template>
          <template v-else>
            上传后立即解析 → 分块 → 向量化，检索立刻可见——适合你自己直灌语料。用户投稿仍强制走审核。
          </template>
        </p>
      </div>
      <el-switch v-model="policy.need_review" :loading="policySaving" @change="onPolicyChange" />
    </section>

    <!-- ===== 上传凭条：拖拽即投 ===== -->
    <UploadDrop
      class="uploader"
      :busy="uploading"
      busy-text="正在解析并入库…"
      hint="支持 md / txt / docx / pdf，单个不超过 300MB；扫描版 PDF 走 OCR 会慢一些"
      @file="onUpload"
    />

    <!-- ===== 文档列表 ===== -->
    <el-empty v-if="!docs.length && !loading" description="该领域还没有资料，拖一个文件上来试试" :image-size="80" />

    <div v-else class="doc-list" v-loading="loading">
      <article v-for="d in docs" :key="d.id" class="doc-row" :class="{ expanding: !!flow[d.id] }">
        <div class="doc-main">
          <!-- 文件 + 来源 -->
          <div class="doc-file">
            <span class="doc-name" :title="d.filename">{{ d.filename }}</span>
            <span class="doc-meta">
              {{ d.uploader_name ? `投稿人 ${d.uploader_name}` : '管理员上传' }} · {{ shortTime(d.created_at) }}
            </span>
          </div>

          <!-- 状态 -->
          <div class="doc-state">
            <StatusPill :text="STATE[d.state]?.text || d.state" :tone="STATE[d.state]?.cls" />
          </div>

          <!-- 块数 -->
          <div class="doc-chunks">
            <template v-if="d.ingested"><b>{{ d.chunk_count }}</b> 块</template>
            <template v-else><span class="dim">未入库</span></template>
          </div>

          <!-- 检索开关（维度二）-->
          <div class="doc-search">
            <el-switch
              v-model="d.searchable"
              size="small"
              :disabled="!d.ingested || !!busyId"
              @change="(v) => onToggleSearch(d, v)"
            />
            <span class="switch-label">
              {{ !d.ingested ? '入库后可开' : (d.searchable ? '参与检索' : '不参与检索') }}
            </span>
          </div>

          <!-- 操作 -->
          <div class="doc-ops">
            <button class="op" @click="openPreview(d)">预览</button>
            <button v-if="!d.ingested" class="op primary" :disabled="!!busyId" @click="approve(d)">
              通过并入库
            </button>
            <button
              v-if="!d.ingested && hasOcrFailure(d)"
              class="op"
              :disabled="!!busyId"
              @click="ingestCached(d)"
            >
              仅用已识别内容入库
            </button>
            <button v-else-if="d.status !== 'approved'" class="op primary" :disabled="!!busyId" @click="approve(d)">
              重新启用
            </button>
            <button v-if="d.status !== 'rejected'" class="op" :disabled="!!busyId" @click="reject(d)">拒绝</button>
            <button v-if="d.status === 'rejected'" class="op" :disabled="!!busyId" @click="approve(d)">恢复</button>
            <button class="op danger" @click="askRemove(d)">删除</button>
          </div>
        </div>

        <!-- ===== 入库过程可视化：点通过后原地展开，四步逐项点亮 ===== -->
        <div v-if="flow[d.id]" class="flow" :class="{ failed: !!flow[d.id].error }">
          <div class="flow-steps">
            <div
              v-for="(s, i) in INGEST_STEPS" :key="i"
              class="flow-step"
              :class="{ done: flow[d.id].step > i, doing: flow[d.id].step === i && !flow[d.id].done, fail: !!flow[d.id].error }"
            >
              <span class="flow-dot">
                <span v-if="flow[d.id].step > i">✓</span>
                <span v-else-if="flow[d.id].step === i && !flow[d.id].error" class="spin"></span>
              </span>
              <span class="flow-label">{{ s }}</span>
            </div>
          </div>
          <div class="flow-track">
            <div class="flow-fill" :style="{ width: flow[d.id].pct + '%' }"></div>
          </div>
          <div class="flow-percent">{{ Math.round(flow[d.id].pct) }}%</div>
          <p class="flow-note" :class="{ bad: !!flow[d.id].error }">{{ flow[d.id].note }}</p>
        </div>

        <!-- 入库失败留存提示 -->
        <p v-else-if="d.error" class="row-error">上次入库失败：{{ d.error }}</p>
      </article>
    </div>

    <!-- ===== 预览抽屉 ===== -->
    <el-drawer v-model="previewOpen" :title="previewData?.filename || '预览'" size="42%">
      <div v-loading="previewLoading" class="preview-body">
        <template v-if="previewData?.ingested">
          <div class="preview-sum">
            共 <b>{{ (previewData?.chunks || []).length }}</b> 个知识块——这就是检索时真正被命中的最小单位。
          </div>
          <div v-for="(c, i) in previewData?.chunks || []" :key="i" class="chunk-card">
            <div class="chunk-title"><span class="chunk-no">{{ i + 1 }}</span>{{ c.title || '（无标题）' }}</div>
            <pre class="chunk-text">{{ c.text }}</pre>
          </div>
        </template>
        <el-empty v-else description="这份资料还没入库，通过审核后才有分块可看" :image-size="70" />
      </div>
    </el-drawer>
  </div>
</template>

<script setup>
// 知识库管理 — M8。
// 两个正交维度：
//   审核（域级策略）—— 上传≠入库，通过才解析分块向量化
//   检索（文件级开关）—— 已入库的资料是否参与问答检索
import { ref, reactive, onMounted, onUnmounted } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import UploadDrop from '../components/UploadDrop.vue'
import PageHeader from '../components/PageHeader.vue'
import StatusPill from '../components/StatusPill.vue'
import {
  fetchDocs, fetchPolicy, savePolicy, uploadDoc,
  reviewDoc, ingestCachedDoc, setDocSearchable, previewDoc, removeDoc, fetchIngestStage,
} from '../api/docs.js'

const domains = [
  { key: 'goose', label: '鹅养殖' },
  { key: 'student', label: '学生事务' },
]
const domain = ref('goose')
const statusFilter = ref('')
const docs = ref([])
const loading = ref(false)
const uploading = ref(false)
const policy = reactive({ need_review: true })
const policySaving = ref(false)

const previewOpen = ref(false)
const previewLoading = ref(false)
const previewData = ref(null)

// ---- 派生展示态 ----
const STATE = {
  pending: { text: '待审核', cls: 'warn' },
  pending_ingest: { text: '待入库', cls: 'warn' },
  live: { text: '检索中', cls: 'ok' },
  hidden: { text: '已入库·检索关', cls: 'muted' },
  rejected: { text: '已拒绝', cls: 'danger' },
}
const shortTime = (t) => (t || '').replace('T', ' ').slice(0, 16)

// ================= 入库过程可视化 =================
// 步骤不再自造（旧版 Math.random 假进度）：入库请求是同步长的，
// 等待期间轮询 /ingest-stage，后端跑到哪个阶段就亮哪个步骤。
const INGEST_STEPS = ['解析文档', '切分知识块', '生成向量', '写入向量库']
const STAGE_STEP = { parse: 0, chunk: 1, embed: 2, write: 3 }
const STAGE_NOTE = {
  parse: '正在解析文档结构…',
  chunk: '正在按标题切分知识块…',
  embed: '正在调用向量模型逐块编码…',
  write: '正在写入向量库…',
}
const flow = ref({})            // docId -> { step, pct, note, done, error }
const busyId = ref(null)        // 正在跑审核/入库的文档 id（互斥，防连点）
const flowTimers = new Map()    // docId -> 轮询 interval
const flowTimeouts = new Set()  // 收尾收起的 setTimeout

const stopFlowTimer = (id) => {
  const t = flowTimers.get(id)
  if (t) { clearInterval(t); flowTimers.delete(id) }
}

const stopAllFlow = () => {
  for (const t of flowTimers.values()) clearInterval(t)
  flowTimers.clear()
  for (const t of flowTimeouts) clearTimeout(t)
  flowTimeouts.clear()
}

const startFlow = (id, progress = null) => {
  flow.value[id] = {
    step: -1, pct: 2, note: '正在排队入库…', done: false, error: '',
    progress: progress || null, recovered: !!progress,
  }
  stopFlowTimer(id)
  flowTimers.set(id, setInterval(async () => {
    const st = flow.value[id]
    if (!st || st.done) { stopFlowTimer(id); return }
    try {
      const r = await fetchIngestStage(id)
      const stage = r.stage
      if (stage && STAGE_STEP[stage] !== undefined) {
        st.step = STAGE_STEP[stage]
        if (stage === 'parse' && r.progress?.unit === 'page' && Number(r.progress.total) > 0) {
          st.progress = r.progress
          const processed = Number(r.progress.processed || 0)
          st.pct = Math.min(96, Math.max(2, Math.round(processed / Number(r.progress.total) * 100)))
          st.note = `正在解析页面 ${processed}/${r.progress.total}`
        } else if ((stage === 'chunk' || stage === 'embed') && r.progress?.unit === 'chunk' && Number(r.progress.total) > 0) {
          st.progress = r.progress
          const processed = Number(r.progress.processed || 0)
          st.pct = stage === 'embed'
            ? Math.min(96, 75 + Math.round(processed / Number(r.progress.total) * 20))
            : 25 + Math.round(processed / Number(r.progress.total) * 20)
          st.note = stage === 'embed'
            ? `正在生成向量 ${processed}/${r.progress.total}`
            : `正在处理知识块 ${processed}/${r.progress.total}`
        } else {
          st.pct = (STAGE_STEP[stage] + 1) * 25 - 8
          st.note = STAGE_NOTE[stage]
        }
      } else if (st.recovered) {
        // 页面切回来后没有原始请求 Promise，阶段清空意味着任务可能已经结束；
        // 重新拉一次文档登记簿确认最终状态，不依赖旧页面的局部状态。
        const latest = await fetchDocs(domain.value, statusFilter.value)
        docs.value = latest.documents || []
        const row = docs.value.find((item) => item.id === id)
        if (row?.ingested) finishFlow(id, row.chunk_count)
        else if (row?.error) finishFlow(id, 0, row.error)
      }
    } catch { /* 轮询失败静默：最终结果以入库请求响应为准 */ }
  }, 800))
}

const finishFlow = (id, chunkCount, err) => {
  stopFlowTimer(id)
  const st = flow.value[id]
  if (!st) return
  st.done = true
  st.pct = 100
  if (err) {
    st.error = err
    st.note = `入库未完成：${err}`
    return
  }
  st.step = 4
  st.note = `已入库 ${chunkCount} 个知识块，检索立即生效`
  // 结果已落到行内「N 块」，动画留 6 秒给人看清楚再收起
  const t = setTimeout(() => {
    delete flow.value[id]
    flowTimeouts.delete(t)
  }, 6000)
  flowTimeouts.add(t)
}

onUnmounted(stopAllFlow)

// ================= 数据加载 =================
const recoverIngestFlows = async () => {
  const candidates = docs.value.filter((row) => !row.ingested && row.state === 'pending_ingest')
  await Promise.all(candidates.map(async (row) => {
    if (flow.value[row.id]) return
    try {
      const r = await fetchIngestStage(row.id)
      if (r.stage || r.progress || row.ingest_progress) startFlow(row.id, r.progress || row.ingest_progress || null)
    } catch { /* 页面恢复时的单条轮询失败不影响列表 */ }
  }))
}

const loadDocs = async (recover = true) => {
  loading.value = true
  try {
    const r = await fetchDocs(domain.value, statusFilter.value)
    docs.value = r.documents || []
    if (typeof r.need_review === 'boolean') policy.need_review = r.need_review
    if (recover) await recoverIngestFlows()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

const loadPolicy = async () => {
  try {
    const r = await fetchPolicy(domain.value)
    policy.need_review = r.need_review
  } catch (e) {
    ElMessage.error(e.message)
  }
}

const switchDomain = (key) => {
  if (domain.value === key) return
  domain.value = key
  stopAllFlow()          // 旧域的轮询/收起定时器全清，切域后不再幽灵更新
  flow.value = {}
  loadPolicy()
  loadDocs()
}

const onPolicyChange = async (v) => {
  policySaving.value = true
  try {
    await savePolicy(domain.value, v)
    ElMessage.success(v
      ? '已开启审核：之后的上传只登记，通过后才向量化入库'
      : '已关闭审核：之后的上传立刻入库并参与检索')
  } catch (e) {
    policy.need_review = !v     // 失败回滚开关
    ElMessage.error(e.message)
  } finally {
    policySaving.value = false
  }
}

// ================= 上传 =================
const onUpload = async (file) => {
  uploading.value = true
  try {
    const form = new FormData()
    form.append('file', file)
    form.append('domain', domain.value)
    const doc = await uploadDoc(form)
    if (doc.ingested) {
      ElMessage.success(`「${doc.filename}」已直接入库：${doc.chunk_count} 块，检索立刻生效`)
    } else {
      ElMessage.success(`「${doc.filename}」已登记待审核，通过后才会入向量库`)
    }
    await loadDocs()
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    uploading.value = false
  }
}

// ================= 审核 / 入库 =================
const approve = async (row) => {
  if (busyId.value) return
  busyId.value = row.id
  const needsIngest = !row.ingested
  if (needsIngest) startFlow(row.id)
  try {
    const updated = await reviewDoc(row.id, 'approved')
    Object.assign(row, updated)
    if (needsIngest) finishFlow(row.id, updated.chunk_count)
    else ElMessage.success(`「${row.filename}」已恢复参与检索`)
  } catch (e) {
    if (needsIngest) finishFlow(row.id, 0, e.message)
    ElMessage.error(e.message)
  } finally {
    busyId.value = null
  }
}

const hasOcrFailure = (row) => /OCR/.test(row.error || '')

const ingestCached = async (row) => {
  if (busyId.value) return
  busyId.value = row.id
  startFlow(row.id)
  try {
    const updated = await ingestCachedDoc(row.id)
    Object.assign(row, updated)
    finishFlow(row.id, updated.chunk_count)
    ElMessage.success(`已用已识别页面入库：${updated.chunk_count} 块`)
  } catch (e) {
    finishFlow(row.id, 0, e.message)
    ElMessage.error(e.message)
  } finally {
    busyId.value = null
  }
}

const reject = async (row) => {
  if (busyId.value) return
  busyId.value = row.id
  try {
    const updated = await reviewDoc(row.id, 'rejected')
    Object.assign(row, updated)
    ElMessage.success(`已拒绝「${row.filename}」，检索不再返回它`)
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    busyId.value = null
  }
}

const onToggleSearch = async (row, v) => {
  try {
    const updated = await setDocSearchable(row.id, v)
    Object.assign(row, updated)
    ElMessage.success(v ? '已开启检索：问答可以引用它了' : '已关闭检索：块还在库里，但问答搜不到')
  } catch (e) {
    row.searchable = !v          // 失败回滚
    ElMessage.error(e.message)
  }
}

const askRemove = async (row) => {
  try {
    await ElMessageBox.confirm(
      `删除「${row.filename}」会连同向量块与源文件一起清掉，不可恢复。确定继续？`,
      '删除资料', { confirmButtonText: '删除', cancelButtonText: '取消', type: 'warning' },
    )
  } catch { return }
  try {
    await removeDoc(row.id)
    ElMessage.success(`已删除「${row.filename}」`)
    await loadDocs()
  } catch (e) {
    ElMessage.error(e.message)
  }
}

// ================= 预览 =================
const openPreview = async (row) => {
  previewOpen.value = true
  previewLoading.value = true
  previewData.value = null
  try {
    previewData.value = await previewDoc(row.id)
  } catch (e) {
    ElMessage.error(e.message)
    previewOpen.value = false
  } finally {
    previewLoading.value = false
  }
}

onMounted(() => {
  loadPolicy()
  loadDocs()
})
</script>

<style scoped>
/* 页头/按钮/徽章样式在 PageHeader.vue / StatusPill.vue / styles/admin.css */
/* ---- 页头右侧控件 ---- */
.status-select {
  width: 118px;
}

/* seg 分段切换样式在 styles/admin.css（全局） */

/* ---- 策略条 ---- */
.policy {
  display: flex;
  align-items: center;
  gap: var(--sp-4);
  padding: var(--sp-4) 20px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: linear-gradient(180deg, var(--side), var(--card));
  box-shadow: var(--shadow-sm);
}

.policy.off {
  background: linear-gradient(180deg, var(--warn-soft), var(--card));
}

.policy-idx {
  flex: 0 0 auto;
  padding: 4px 10px;
  border-radius: 7px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: .74rem;
  letter-spacing: .06em;
}

.policy-text {
  flex: 1;
  min-width: 0;
}

.policy-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin: 0;
  font-size: .95rem;
  font-weight: 600;
  color: var(--ink);
}

.policy-desc {
  margin: 5px 0 0;
  font-size: .8rem;
  line-height: 1.6;
  color: var(--muted);
}

.policy-desc b {
  color: var(--ink-2);
}

/* ---- 列表 ---- */
.doc-list {
  display: flex;
  flex-direction: column;
  gap: 10px;
}

.doc-row {
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--card);
  box-shadow: var(--shadow-sm);
  transition: box-shadow .18s, border-color .18s;
}

.doc-row:hover {
  box-shadow: var(--shadow);
}

.doc-row.expanding {
  border-color: var(--accent-line);
}

.doc-main {
  display: grid;
  grid-template-columns: minmax(0, 2.4fr) 110px 88px 150px minmax(200px, auto);
  align-items: center;
  gap: 14px;
  padding: 15px 20px;
}

.doc-file {
  min-width: 0;
}

.doc-name {
  display: block;
  font-size: .93rem;
  font-weight: 600;
  color: var(--ink);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.doc-meta {
  display: block;
  margin-top: 3px;
  font-size: .76rem;
  color: var(--faint);
}

.doc-chunks {
  font-size: .84rem;
  color: var(--ink-2);
}

.doc-chunks b {
  font-size: 1rem;
  color: var(--ink);
}

.dim {
  color: var(--faint);
  font-size: .78rem;
}

.doc-search {
  display: flex;
  align-items: center;
  gap: 8px;
}

.switch-label {
  font-size: .76rem;
  color: var(--muted);
  white-space: nowrap;
}

.doc-ops {
  display: flex;
  justify-content: flex-end;
  gap: 4px;
}

/* ---- 入库过程 ---- */
.flow {
  padding: 4px 20px 18px;
  animation: flowIn .22s ease;
}

.flow.failed {
  border-top: 1px dashed var(--danger-line);
  margin-top: 2px;
  padding-top: 14px;
}

@keyframes flowIn {
  from { opacity: 0; transform: translateY(-4px); }
  to { opacity: 1; transform: none; }
}

.flow-steps {
  display: flex;
  gap: 26px;
  flex-wrap: wrap;
  margin-bottom: 10px;
}

.flow-step {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: .8rem;
  color: var(--faint);
  transition: color .2s;
}

.flow-step.doing {
  color: var(--accent);
  font-weight: 600;
}

.flow-step.done {
  color: var(--ok);
}

.flow-dot {
  display: grid;
  place-items: center;
  width: 18px;
  height: 18px;
  border-radius: 50%;
  border: 1.5px solid currentColor;
  font-size: .68rem;
  line-height: 1;
}

.flow-step.doing .flow-dot {
  background: var(--accent-soft);
}

.flow-step.done .flow-dot {
  background: var(--ok-soft);
  border-color: var(--ok);
}

.spin {
  width: 7px;
  height: 7px;
  border-radius: 50%;
  background: var(--accent);
  animation: pulse 1s ease-in-out infinite;
}

@keyframes pulse {
  0%, 100% { opacity: 1; transform: scale(1); }
  50% { opacity: .35; transform: scale(.6); }
}

.flow-track {
  height: 4px;
  border-radius: 999px;
  background: var(--line-soft);
  overflow: hidden;
}

.flow-fill {
  height: 100%;
  border-radius: 999px;
  background: linear-gradient(90deg, var(--accent-2), var(--accent));
  transition: width .34s linear;
}

.flow-percent {
  margin-top: 6px;
  text-align: right;
  color: var(--accent);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.flow.failed .flow-fill {
  background: var(--danger);
}

.flow-note {
  margin: 8px 0 0;
  font-size: .78rem;
  color: var(--muted);
}

.flow-note.bad {
  color: var(--danger);
}

.row-error {
  margin: 0;
  padding: 0 20px 14px;
  font-size: .78rem;
  color: var(--danger);
}

/* ---- 预览 ---- */
.preview-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.preview-sum {
  font-size: .8rem;
  color: var(--muted);
}

.chunk-card {
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  padding: 12px 14px;
  background: var(--side);
}

.chunk-title {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 7px;
  font-size: .84rem;
  font-weight: 600;
  color: var(--ink-2);
}

.chunk-no {
  display: grid;
  place-items: center;
  width: 20px;
  height: 20px;
  border-radius: 6px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: .7rem;
}

.chunk-text {
  margin: 0;
  font-family: inherit;
  font-size: .82rem;
  color: var(--ink-2);
  line-height: 1.75;
  white-space: pre-wrap;
  word-break: break-word;
}
/* ---- 窄屏：固定列网格降为两列 ---- */
@media (max-width: 1024px) {
  .docs-view {
    padding: var(--sp-4) var(--sp-4) var(--sp-6);
  }

  .doc-main {
    grid-template-columns: minmax(0, 1fr) 110px;
    row-gap: var(--sp-2);
  }

  .doc-search {
    grid-column: 1 / -1;
  }

  .doc-ops {
    grid-column: 1 / -1;
    justify-content: flex-start;
  }
}
</style>

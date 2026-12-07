<template>
  <div class="workspace-view stats-view">
    <PageHeader
      title="数据看板"
      sub="问答质量与知识利用情况一览——哪类问题没人答上、哪些资料真正被用到了、引擎跑分如何。"
    />

    <div class="seg">
      <button
        v-for="t in tabs" :key="t.key"
        class="seg-btn" :class="{ on: tab === t.key }"
        @click="switchTab(t.key)"
      >{{ t.label }}</button>
    </div>

    <!-- 未解答问题 -->
    <div v-if="tab === 'unanswered'">
      <el-alert type="info" :closable="false" class="stats-tip">
        统计口径：助手回复以「知识库中暂无…」开头的轮次视为一次拒答；紧随其后的用户提问即未解答问题；「反问」轮次单独计数。
      </el-alert>
      <el-table v-loading="loadingUnanswered" :data="unanswered" stripe>
        <el-table-column prop="question" label="未解答问题" min-width="260" show-overflow-tooltip />
        <el-table-column prop="count" label="出现次数" width="100" align="center" />
        <el-table-column prop="clarify_count" label="被反问次数" width="110" align="center" />
        <el-table-column prop="last_at" label="最近提问时间" width="180" />
      </el-table>
      <el-empty v-if="!loadingUnanswered && unanswered.length === 0" description="暂无拒答记录" />
    </div>

    <!-- 引用频次 -->
    <div v-else-if="tab === 'citations'">
      <el-alert type="info" :closable="false" class="stats-tip">
        统计口径：每次回答引用某文档记 1 次（同轮重复引用不重复计数），反映各知识文档的实际利用率。
      </el-alert>
      <el-table v-loading="loadingCitations" :data="citations" stripe>
        <el-table-column prop="source" label="知识文档" min-width="260" show-overflow-tooltip />
        <el-table-column prop="count" label="被引用次数" width="120" align="center" />
        <el-table-column prop="last_at" label="最近引用时间" width="180" />
      </el-table>
      <el-empty v-if="!loadingCitations && citations.length === 0" description="暂无引用记录" />
    </div>

    <!-- 评测报告（admin） -->
    <div v-else-if="tab === 'eval'" class="eval-pane">
      <div class="eval-toolbar">
        <div class="eval-status">
          <template v-if="evalRun">
            <el-tag v-if="evalRun.status === 'running'" type="warning">
              评测进行中 {{ evalRun.progress || '' }}
            </el-tag>
            <el-tag v-else-if="evalRun.status === 'done'" type="success">
              最近评测 #{{ evalRun.id }} · {{ fmtTime(evalRun.started_at) }}
            </el-tag>
            <el-tag v-else type="danger">最近评测失败</el-tag>
          </template>
          <span v-else class="eval-empty-hint">还没有评测记录，点右侧按钮跑第一次</span>
        </div>
        <el-button
          type="primary"
          :loading="evalRun && evalRun.status === 'running'"
          :disabled="evalRun && evalRun.status === 'running'"
          @click="startEval"
        >
          {{ evalRun && evalRun.status === 'running' ? '评测中…' : '运行评测' }}
        </el-button>
      </div>

      <el-alert v-if="evalError" type="error" :closable="false" class="stats-tip" :title="`评测数据加载失败：${evalError}`" />
      <el-alert v-if="evalRun && evalRun.status === 'failed'" type="error" :closable="false" class="stats-tip">
        评测执行失败：{{ (evalRun.error || '').slice(0, 200) }}
      </el-alert>

      <!-- 总指标卡 -->
      <div v-if="evalRun && evalRun.status === 'done'" class="eval-cards">
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.hit_rate_at_5) }}</div>
          <div class="eval-card-label">Hit Rate@5（库内题检索命中率）</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ num(evalRun.mrr) }}</div>
          <div class="eval-card-label">MRR（相关块平均排位）</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.refusal_accuracy) }}</div>
          <div class="eval-card-label">拒答正确率（库外题）</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.kw_hit_rate) }}</div>
          <div class="eval-card-label">答案通过率（必答点/旧关键词）</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.answer_score) }}</div>
          <div class="eval-card-label">答案要点覆盖率</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.support_rate) }}</div>
          <div class="eval-card-label">答案支持率（生成后自评）</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ num(evalRun.avg_confidence) }}</div>
          <div class="eval-card-label">平均答案置信度</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">{{ pct(evalRun.selfcheck_parse_error_rate) }}</div>
          <div class="eval-card-label">自评解析失败率</div>
        </div>
        <div class="eval-card">
          <div class="eval-card-num">
            <template v-if="evalRun.avg_elapsed_ms != null">{{ evalRun.avg_elapsed_ms }}<span class="eval-card-unit">ms</span></template>
            <template v-else>-</template>
          </div>
          <div class="eval-card-label">平均单题耗时</div>
        </div>
      </div>

      <!-- 历次趋势 -->
      <div v-if="evalRuns.length > 0" class="eval-section">
        <h3>历次评测趋势</h3>
        <div ref="trendRef" class="eval-trend"></div>
      </div>

      <!-- 逐题明细 -->
      <div v-if="evalRun && evalRun.status === 'done'" class="eval-section">
        <h3>逐题明细（共 {{ details.length }} 题）</h3>
        <el-table v-loading="loadingDetails" :data="details" stripe row-key="qid">
          <el-table-column type="expand">
            <template #default="{ row }">
              <div class="eval-detail-body">
                <p><b>引擎回答：</b></p>
                <pre class="eval-answer">{{ row.answer }}</pre>
                <p v-if="row.sources.length"><b>引用来源：</b></p>
                <ul v-if="row.sources.length" class="eval-sources">
                  <li v-for="(s, i) in row.sources" :key="i">
                    {{ s.title }}（{{ s.source }}，score {{ Number(s.score).toFixed(2) }}）
                  </li>
                </ul>
                <p v-if="row.kw_matched.length"><b>命中要点：</b>{{ row.kw_matched.join('、') }}</p>
                <p v-if="row.answer_missing && row.answer_missing.length"><b>遗漏必答点：</b>{{ row.answer_missing.join('、') }}</p>
                <p v-if="row.answer_forbidden && row.answer_forbidden.length" class="eval-selfcheck-warn"><b>命中禁止点：</b>{{ row.answer_forbidden.join('、') }}</p>
                <p v-if="row.selfcheck && row.selfcheck.supported === false"><b>生成后自评：</b>
                  <span class="eval-selfcheck-warn">
                    资料支持不足（置信度 {{ row.selfcheck.confidence }}）{{ row.selfcheck.note ? '：' + row.selfcheck.note : '' }}
                  </span>
                  <template v-if="row.selfcheck.missing && row.selfcheck.missing.length">
                    <br />遗漏点：{{ row.selfcheck.missing.join('；') }}
                  </template>
                </p>
              </div>
            </template>
          </el-table-column>
          <el-table-column prop="qid" label="#" width="56" align="center" />
          <el-table-column label="类型" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="typeTag(row.type)">{{ typeLabel(row.type) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column prop="question" label="问题" min-width="220" show-overflow-tooltip />
          <el-table-column label="检索命中" width="90" align="center">
            <template #default="{ row }">
              <el-tag size="small" :type="row.hit_at_5 ? 'success' : 'danger'">
                {{ row.hit_at_5 ? `第${row.first_relevant_rank}条` : '未命中' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="答案判定" width="110" align="center">
            <template #default="{ row }">
              <!-- absent 题看拒答是否正确；其余题看关键词是否命中 -->
              <el-tag v-if="row.type === 'absent'" size="small" :type="row.refused_ok ? 'success' : 'danger'">
                {{ row.refused_ok ? '正确拒答' : '误答' }}
              </el-tag>
              <el-tag v-else-if="row.kw_hit === null" size="small" type="info">-</el-tag>
              <el-tag v-else size="small" :type="row.kw_hit ? 'success' : 'danger'">
                {{ row.kw_hit ? '评测通过' : '要点不足' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="改写" width="70" align="center">
            <template #default="{ row }">{{ row.attempts }} 次</template>
          </el-table-column>
          <el-table-column label="自评" width="90" align="center">
            <template #default="{ row }">
              <el-tag v-if="!row.selfcheck || row.selfcheck.supported === undefined || row.selfcheck.supported === null"
                      size="small" type="info">-</el-tag>
              <el-tag v-else size="small" :type="row.selfcheck.supported ? 'success' : 'warning'">
                {{ row.selfcheck.supported ? '有据' : '依据不足' }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="耗时" width="90" align="center">
            <template #default="{ row }">{{ (row.elapsed_ms / 1000).toFixed(1) }}s</template>
          </el-table-column>
        </el-table>
      </div>
    </div>
  </div>
</template>

<script setup>
// 数据看板 — 归属：M6+ 管理线（登录可见；评测报告 tab 仅 admin）。
// 评测报告：黄金集跑分结果可视化——总指标卡 + 历次趋势 + 逐题明细；
// 「运行评测」后台跑，前端轮询 latest 的 status/progress，跑完自动刷新。
import { ref, computed, onMounted, onBeforeUnmount, nextTick, watch } from 'vue'
import { ElMessage } from 'element-plus'
import * as echarts from 'echarts'
import PageHeader from '../components/PageHeader.vue'
import { get, post } from '../api/rest.js'
import { authState } from '../api/auth.js'

const isAdmin = computed(() => authState.user?.role === 'admin')

// 分段导航（替代 el-tabs，与知识库/用户管理页保持同一套视觉）
const tabs = computed(() => {
  const base = [
    { key: 'unanswered', label: '未解答问题' },
    { key: 'citations', label: '引用频次' },
  ]
  if (isAdmin.value) base.push({ key: 'eval', label: '评测报告' })
  return base
})

const switchTab = (k) => {
  tab.value = k
  onTabChange(k)
}

const tab = ref('unanswered')
const unanswered = ref([])
const citations = ref([])
const loadingUnanswered = ref(false)
const loadingCitations = ref(false)

// ---- 评测报告状态 ----
const evalRun = ref(null)        // 最近一次评测（可能 running）
const evalRuns = ref([])         // 历次评测（趋势图）
const details = ref([])          // 当前展示的逐题明细
const loadingDetails = ref(false)
const evalError = ref('')        // 评测数据加载失败的原因（不再静默吞掉）
const trendRef = ref(null)
let trendChart = null
let pollTimer = null

const pct = (v) => (v === null || v === undefined ? '-' : `${(v * 100).toFixed(1)}%`)
const num = (v) => (v === null || v === undefined ? '-' : Number(v).toFixed(3))
const fmtTime = (iso) => (iso ? iso.replace('T', ' ').slice(0, 16) : '-')

const typeLabel = (t) => ({ direct: '直球', colloquial: '口语', absent: '库外', 'multi-turn': '多轮' }[t] || t)
const typeTag = (t) => ({ direct: '', colloquial: 'warning', absent: 'danger', 'multi-turn': 'success' }[t] || 'info')

const loadUnanswered = async () => {
  loadingUnanswered.value = true
  try {
    unanswered.value = (await get('/api/admin/stats/unanswered')).items
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loadingUnanswered.value = false
  }
}

const loadCitations = async () => {
  loadingCitations.value = true
  try {
    citations.value = (await get('/api/admin/stats/citations')).items
  } catch (e) {
    ElMessage.error(e.message || '加载失败')
  } finally {
    loadingCitations.value = false
  }
}

// ---- 评测：加载最近一次 + 历次 + 明细 ----
const loadEval = async () => {
  evalError.value = ''
  try {
    const { run } = await get('/api/eval/runs/latest')
    evalRun.value = run
    const { runs } = await get('/api/eval/runs?limit=20')
    evalRuns.value = runs
    if (run && run.status === 'done') {
      await loadDetails(run.id)
      await nextTick()
      renderTrend()
    } else if (run && run.status === 'running') {
      startPolling()
    }
  } catch (e) {
    // 401/403（票失效或非 admin）由 rest.js 统一提示；这里把原因亮出来，不静默
    evalError.value = e.message || '未知错误'
  }
}

const loadDetails = async (runId) => {
  loadingDetails.value = true
  try {
    const data = await get(`/api/eval/runs/${runId}`)
    details.value = data.details
  } catch (e) {
    ElMessage.error(e.message || '加载明细失败')
  } finally {
    loadingDetails.value = false
  }
}

const startEval = async () => {
  try {
    await post('/api/eval/run', { domain: 'goose' })
    ElMessage.success('评测已开始，20 题约需几分钟，可先做别的')
    await loadEval()
    startPolling()
  } catch (e) {
    ElMessage.error(e.message || '启动评测失败')
  }
}

// ---- 轮询：评测在跑时每 3 秒拉一次进度，跑完刷新报告 ----
const startPolling = () => {
  stopPolling()
  pollTimer = setInterval(async () => {
    try {
      const { run } = await get('/api/eval/runs/latest')
      evalRun.value = run
      if (!run || run.status !== 'running') {
        stopPolling()
        if (run && run.status === 'done') {
          ElMessage.success('评测完成')
          await loadEval()
        }
      }
    } catch (e) {
      console.warn('轮询评测进度失败:', e)
    }
  }, 3000)
}
const stopPolling = () => {
  if (pollTimer) { clearInterval(pollTimer); pollTimer = null }
}

// ---- 趋势图：四个指标随评测次数的变化 ----
const renderTrend = () => {
  if (!trendRef.value) return
  // 按时间正序（接口返回倒序）
  const runs = [...evalRuns.value].filter((r) => r.status === 'done').reverse()
  if (!runs.length) return
  if (!trendChart) trendChart = echarts.init(trendRef.value)
  const xs = runs.map((r) => `#${r.id}`)
  const series = (name, key) => ({
    name, type: 'line', smooth: true,
    data: runs.map((r) => (r[key] === null || r[key] === undefined ? null : +(r[key] * 100).toFixed(1))),
  })
  trendChart.setOption({
    tooltip: { trigger: 'axis', valueFormatter: (v) => (v === null ? '-' : `${v}%`) },
    legend: { bottom: 0 },
    grid: { left: 46, right: 16, top: 16, bottom: 40 },
    xAxis: { type: 'category', data: xs },
    yAxis: { type: 'value', max: 100, axisLabel: { formatter: '{value}%' } },
    series: [
      series('Hit Rate@5', 'hit_rate_at_5'),
      series('MRR×100', 'mrr'),
      series('拒答正确率', 'refusal_accuracy'),
      series('关键词命中率', 'kw_hit_rate'),
      series('答案要点覆盖率', 'answer_score'),
      series('答案支持率', 'support_rate'),
    ],
  })
}

const onResize = () => trendChart && trendChart.resize()

const onTabChange = (name) => {
  if (name === 'unanswered' && unanswered.value.length === 0) loadUnanswered()
  if (name === 'citations' && citations.value.length === 0) loadCitations()
  if (name === 'eval') {
    loadEval()
    nextTick(() => renderTrend())
  }
}

// admin 身份变化（登录/登出/降权）时重拉当前 tab 数据
watch(() => authState.user, () => {
  if (tab.value === 'eval' && isAdmin.value) loadEval()
})

onMounted(() => {
  loadUnanswered()
  window.addEventListener('resize', onResize)
})
onBeforeUnmount(() => {
  stopPolling()
  window.removeEventListener('resize', onResize)
  if (trendChart) { trendChart.dispose(); trendChart = null }
})
</script>

<style scoped>
/* 页头/分段切换样式在 PageHeader.vue / styles/admin.css（全局） */
.stats-tip {
  margin-bottom: 14px;
}

/* ---- 评测报告 ---- */
.eval-toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 14px;
}

.eval-status {
  display: flex;
  align-items: center;
  gap: 8px;
}

.eval-empty-hint {
  font-size: 0.85rem;
  color: var(--faint);
}

.eval-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
  gap: var(--sp-3);
  margin-bottom: 20px;
}

.eval-card {
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: var(--radius);
  padding: 16px 18px;
  box-shadow: var(--shadow-sm);
  transition: box-shadow .18s, transform .18s;
}

.eval-card:hover {
  box-shadow: var(--shadow);
  transform: translateY(-1px);
}

.eval-card-num {
  font-size: 1.65rem;
  font-weight: 650;
  letter-spacing: -.02em;
  color: var(--ink);
  line-height: 1.1;
}

.eval-card-unit {
  font-size: 0.8rem;
  font-weight: 400;
  color: var(--faint);
  margin-left: 3px;
}

.eval-card-label {
  margin-top: 6px;
  font-size: 0.78rem;
  color: var(--muted);
}

.eval-section {
  margin-top: 18px;
}

.eval-section h3 {
  margin: 0 0 10px;
  font-size: 0.95rem;
  color: var(--ink-2);
}

.eval-trend {
  width: 100%;
  height: 260px;
  background: var(--card);
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
}

.eval-detail-body {
  padding: 8px 20px 12px 56px;
  font-size: 0.85rem;
  color: var(--ink-2);
}

.eval-detail-body p {
  margin: 6px 0 4px;
}

.eval-answer {
  margin: 0;
  padding: 10px 12px;
  background: var(--side);
  border-radius: var(--radius-sm);
  white-space: pre-wrap;
  word-break: break-all;
  font-family: inherit;
  max-height: 240px;
  overflow: auto;
}

.eval-sources {
  margin: 4px 0;
  padding-left: 18px;
  color: var(--ink-2);
}

.eval-selfcheck-warn {
  color: var(--warn);
}

/* ---- 窄屏 ---- */
@media (max-width: 1024px) {
  .stats-view {
    padding: var(--sp-4) var(--sp-4) var(--sp-6);
  }
}
</style>

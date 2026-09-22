<template>
  <div class="models-view">
    <PageHeader
      title="模型设置"
      sub="切换各节点使用的模型。保存会先做连通性测试，通过后才落库，下一次提问即生效。"
    >
      <button class="ghost-btn" :disabled="loading" @click="load">刷新</button>
    </PageHeader>

    <!-- 问答状态机：写成图而不是列表 ——「判定不过会绕回检索重来」这种回环，
         链式文字说明根本表达不出来。整图压成「一条紧凑主干 + 检索内部展开」两段，
         既不再用一张大图吃掉整屏，又能把 RAG 的几个节点摊开讲清。 -->
    <section class="flow-card">
      <div class="flow-head">
        <h3>问答状态机</h3>
        <p>
          一次提问从进来到出答案的流转：主干走一遍，回环与旁路在下方另起一行；
          浅色面板把「混合检索」节点内部（RAG 全流程）摊开。
          主色描边 = 使用下方可配置的模型，虚线框 = 按条件才走。
        </p>
      </div>

      <div class="flow-diagram">
        <svg
          :viewBox="`0 0 ${FLOW_W} ${FLOW_H}`"
          class="flow-svg"
          role="img"
          aria-label="geoAgent 问答流程状态机（含 RAG 检索内部流水线）"
        >
          <defs>
            <marker
              id="fs-arrow" viewBox="0 0 10 10" refX="8" refY="5"
              markerWidth="6" markerHeight="6" orient="auto-start-reverse"
            >
              <path
                d="M2 1L8 5L2 9" fill="none" stroke="context-stroke" stroke-width="1.5"
                stroke-linecap="round" stroke-linejoin="round"
              />
            </marker>
          </defs>

          <!-- ① 主干逐段流转 -->
          <path
            v-for="(d, i) in mainArrows" :key="'a' + i"
            :d="d" class="fs-link" marker-end="url(#fs-arrow)"
          />

          <!-- ② 主干节点（小型节点：标题 + 该节点实际用的模型/触发条件） -->
          <g v-for="n in flowNodes" :key="n.key">
            <rect
              :x="n.x" :y="MAIN_Y" :width="NODE_W" :height="NODE_H" rx="7"
              class="fs-box" :class="{ 'is-model': !!n.node, 'is-side': !!n.side }"
            />
            <text
              :x="n.x + NODE_W / 2" :y="MAIN_Y + 19"
              class="fs-title" text-anchor="middle"
            >{{ n.title }}</text>
            <text
              v-if="n.node" :x="n.x + NODE_W / 2" :y="MAIN_Y + 35"
              class="fs-model" text-anchor="middle"
            >{{ shortModel(current(n.node)) }}</text>
            <text
              v-else :x="n.x + NODE_W / 2" :y="MAIN_Y + 35"
              class="fs-note" text-anchor="middle"
            >{{ n.note }}</text>
          </g>

          <!-- ③ 判官未通过 → 改写问法（虚线 = 条件分支） -->
          <path :d="failArrow" class="fs-link fs-link-dash" marker-end="url(#fs-arrow)" />
          <text :x="branchCX + 12" :y="MAIN_Y + NODE_H + 17" class="fs-edge">未通过</text>
          <g>
            <rect
              :x="branchX" :y="BRANCH_Y" :width="NODE_W" :height="BRANCH_H" rx="7"
              class="fs-box is-side"
            />
            <text :x="branchCX" :y="BRANCH_Y + 17" class="fs-title" text-anchor="middle">改写问法</text>
            <text :x="branchCX" :y="BRANCH_Y + 31" class="fs-note" text-anchor="middle">换个角度再检索</text>
          </g>

          <!-- ④ 改写 → 绕回「混合检索」（回环） -->
          <path :d="loopArrow" class="fs-link fs-link-loop" marker-end="url(#fs-arrow)" />
          <text :x="LOOP_LABEL_X" :y="LOOP_LABEL_Y" class="fs-edge" text-anchor="end">绕回检索</text>

          <!-- ⑤ 模糊问题 → 反问用户，本轮结束（退出路径，不硬答） -->
          <text :x="branchCX + NODE_W / 2 + 44" :y="BRANCH_Y + 24" class="fs-edge">
            ↳ 问题模糊 → 先反问用户一次，本轮结束（不硬答）
          </text>

          <!-- ⑥ 从「混合检索」下钻到节点内部 -->
          <path :d="drillArrow" class="fs-link fs-link-drill" marker-end="url(#fs-arrow)" />

          <!-- ⑦ 混合检索 · 节点内部（RAG 流水线） -->
          <rect
            :x="PANEL.x" :y="PANEL.y" :width="PANEL.w" :height="PANEL.h" rx="10"
            class="fs-panel"
          />
          <text :x="PANEL.x + 18" :y="PANEL.y + 24" class="fs-panel-title">
            混合检索 · 节点内部（RAG 流水线）
          </text>
          <text
            :x="PANEL.x + PANEL.w - 18" :y="PANEL.y + 24"
            class="fs-panel-hint" text-anchor="end"
          >config retrieve.mode = hybrid</text>

          <!-- 面板内流转线 + 精排旁路 -->
          <path
            v-for="(d, i) in ragArrows" :key="'r' + i"
            :d="d" class="fs-link fs-link-thin" marker-end="url(#fs-arrow)"
          />
          <path :d="rerankBypass" class="fs-link fs-link-bypass" marker-end="url(#fs-arrow)" />
          <text :x="BYPASS_LABEL_X" :y="BYPASS_LABEL_Y" class="fs-edge" text-anchor="middle">
            精排关闭 / 调用失败 → 退回 RRF 排序
          </text>

          <!-- 面板内节点 -->
          <g v-for="n in ragNodes" :key="n.key">
            <rect
              :x="n.x" :y="n.y" :width="n.w" :height="n.h" rx="6"
              class="fs-box" :class="{ 'is-model': !!n.model }"
            />
            <text :x="n.x + n.w / 2" :y="n.y + 17" class="fs-rag-title" text-anchor="middle">{{ n.title }}</text>
            <text
              v-if="n.model" :x="n.x + n.w / 2" :y="n.y + 31"
              class="fs-rag-model" text-anchor="middle"
            >{{ shortModel(current(n.model)) }}</text>
            <text
              v-else :x="n.x + n.w / 2" :y="n.y + 31"
              class="fs-rag-note" text-anchor="middle"
            >{{ n.note }}</text>
          </g>
        </svg>
      </div>

      <div class="flow-legend">
        <span><i class="lg lg-model"></i>该节点使用可配置的模型</span>
        <span><i class="lg lg-side"></i>按条件才走的旁路</span>
        <span><i class="lg lg-flow"></i>正常流转</span>
        <span><i class="lg lg-branch"></i>条件分支 / 回环</span>
        <span><i class="lg lg-panel"></i>节点内部（RAG 展开）</span>
      </div>

      <p class="flow-note">
        附件轮跳过判定与改写，直接把附件当资料生成；知识库无命中且本轮无附件时才联网兜底；
        判为模糊先反问一次（上轮问过就不再问，改成就现有资料作答）。
        评测（黄金集）刻意不接联网，量的是知识库本身的质量。
      </p>
    </section>

    <div class="node-cards" v-loading="loading">
      <div v-for="n in nodeDefs" :key="n.node" class="node-card">
        <div class="node-head">
          <span class="node-icon"><el-icon><component :is="n.icon" /></el-icon></span>
          <div class="node-title">
            <h3>{{ n.title }}</h3>
            <p>{{ n.desc }}</p>
          </div>
          <StatusPill :text="sourceLabel(n.node)" :tone="sourceTone(n.node)" />
        </div>

        <div class="node-body">
          <el-select
            v-model="draft[n.node]"
            class="model-select"
            filterable allow-create default-first-option
            placeholder="选择或输入模型名"
            @change="clearTest(n.node)"
          >
            <el-option v-for="o in optionsFor(n.node)" :key="o" :label="o" :value="o" />
          </el-select>
          <el-button
            :loading="testing[n.node]"
            :disabled="!draft[n.node]"
            @click="test(n.node)"
          >测试</el-button>
          <el-button
            type="primary"
            :loading="saving === n.node"
            :disabled="!draft[n.node]"
            @click="save(n.node)"
          >保存</el-button>
        </div>

        <div class="node-foot">
          <span class="foot-current">当前生效：<b>{{ current(n.node) }}</b></span>
          <span v-if="testResult[n.node]" class="test-result" :class="testResult[n.node].ok ? 'ok' : 'bad'">
            {{ testResult[n.node].ok ? '✓ 可用' : '✗ 不可用' }}
          </span>
        </div>
      </div>
    </div>

    <p class="hint">
      清单只列「DashScope 原生端点上实测可用」的模型。可手动输入清单外的模型名，但保存前的连通性测试必须通过。
      注意：百炼控制台里能看到的部分模型（如 qwen3.8-flash、kimi-k3）只在兼容端点上可用，本项目走原生端点，填了会报 url error。
    </p>
  </div>
</template>

<script setup>
// 模型设置 — admin 专属。只暴露「判官 judge / 生成 generate」两个节点，
// 换千问模型，保存即下次提问生效（后端先做连通性测试，失败不落库）。
import { ref, computed, onMounted } from 'vue'
import { ElMessage } from 'element-plus'
import { Finished, MagicStick, CircleCheck, Picture, Sort } from '@element-plus/icons-vue'
import PageHeader from '../components/PageHeader.vue'
import StatusPill from '../components/StatusPill.vue'
import { fetchModelOptions, fetchModels, saveModels, testModel } from '../api/models.js'

const domains = [
  { key: 'goose', label: '鹅养殖' },
  { key: 'student', label: '学生事务' },
]
// 五个节点全部暴露。历史教训：这里曾经只有 judge/generate，
// 于是 selfcheck 在后台完全看不到、也就没人去改它 —— 它欠费时整条问答直接挂，
// 报错却指向"LLM 调用失败"，排查了很久。所有可配节点都必须在这里。
const nodeDefs = [
  { node: 'judge', title: '判官节点', desc: '检索后判断资料能否回答用户问题、给命中块打分把关', icon: Finished },
  { node: 'generate', title: '生成节点', desc: '依据检索到的资料生成最终回答（直接决定回答质量）', icon: MagicStick },
  { node: 'selfcheck', title: '自评节点', desc: '生成后核查答案是否被资料支持，不达标会提示「部分回答」', icon: CircleCheck },
  { node: 'vision', title: '视觉节点', desc: '把用户上传的图片转写成文字问题，必须是多模态模型', icon: Picture },
  { node: 'rerank', title: '重排节点', desc: '宽召回后按相关度精排，调用失败会自动退回 RRF 排序', icon: Sort },
]

const ALL_NODES = nodeDefs.map((n) => n.node)
const nodeBlank = () => Object.fromEntries(ALL_NODES.map((n) => [n, null]))
const draftBlank = () => Object.fromEntries(ALL_NODES.map((n) => [n, '']))
const testingBlank = () => Object.fromEntries(ALL_NODES.map((n) => [n, false]))


// ---- 问答状态机（与 core/engine.py 的流程一一对应）----
// 为什么是图不是列表：判定不通过会「改写问法 → 绕回检索」重来，
// 这种回环用链式文字说明表达不出来，画出来才一眼看懂。
// 为什么放在模型设置页：节点卡片只说"判官用这个模型"，没人知道判官在流程的哪一步。
// 为什么要拆两段：一列大盒子纵排会把整屏吃掉，而「检索」恰恰是最需要展开说明的一步
// （RAG 的向量化/双通道/RRF/精排全藏在 retrieve 一个节点里）。所以主干压成一条紧凑横向流水，
// 检索内部单独用一个浅色面板摊开。

const FLOW_W = 1024                // 设计稿宽度（含右侧 RAG 面板）
const FLOW_H = 342                 // 主干 + 回环带 + RAG 面板，约为此前单列图的 4 成高

// —— 主干：9 个小型节点横排，间距只留箭头的长度 ——
const NODE_W = 96
const NODE_H = 44
const STEP = 112                   // 节点水平步距（96 + 16 间隙）
const START_X = 12
const MAIN_Y = 18
const nodeX = (i) => START_X + i * STEP
const nodeCX = (i) => nodeX(i) + NODE_W / 2

const flowNodes = [
  { key: 'ask', title: '用户提问', note: '文字/图片/附件' },
  { key: 'vision', title: '多模态转写', node: 'vision' },
  { key: 'ctx', title: '指代消解', note: '仅有多轮历史时' },
  { key: 'retr', title: '混合检索', node: 'rerank' },
  { key: 'judge', title: '判官判定', node: 'judge' },
  { key: 'web', title: '联网兜底', note: '库内无命中时', side: true },
  { key: 'gen', title: '生成回答', node: 'generate' },
  { key: 'check', title: '自评核查', node: 'selfcheck' },
  { key: 'done', title: '返回回答', note: '附来源/耗时' },
].map((n, i) => ({ ...n, x: nodeX(i) }))

// 主干逐段箭头：右边缘 → 下一节点左边缘
const mainArrows = flowNodes.slice(0, -1).map(
  (n) => `M${n.x + NODE_W} ${MAIN_Y + NODE_H / 2} L${n.x + STEP - 3} ${MAIN_Y + NODE_H / 2}`,
)

// —— 回环带：判官判定下方另起一行放「改写问法」，再折回混合检索 ——
const BRANCH_Y = 92
const BRANCH_H = 38
const branchX = flowNodes[4].x                  // 与「判官判定」同列
const branchCX = branchX + NODE_W / 2
const RETR_CX = nodeCX(3)                       // 「混合检索」中轴，回环的落点

const failArrow = `M${branchCX} ${MAIN_Y + NODE_H} L${branchCX} ${BRANCH_Y - 3}`
// L 形回环：改写下 → 竖直下行 → 水平折回 → 竖直上行进检索节点底边
const loopArrow =
  `M${branchCX} ${BRANCH_Y + BRANCH_H} L${branchCX} 148 L${RETR_CX} 148 L${RETR_CX} ${MAIN_Y + NODE_H + 4}`
const LOOP_LABEL_X = branchCX - 56
const LOOP_LABEL_Y = 143

// —— 下钻：从「混合检索」左下角拉一条虚线进 RAG 面板 ——
const PANEL = { x: 6, y: 166, w: FLOW_W - 12, h: 162 }
const drillArrow = `M${flowNodes[3].x + 6} ${MAIN_Y + NODE_H} L${flowNodes[3].x + 6} ${PANEL.y - 3}`

// —— RAG 面板内部：查询 →（向量化 ‖ jieba 分词）→（向量召回 ‖ BM25 召回）→ RRF → 精排 → top_k ——
const ragNodes = [
  { key: 'q', x: 24, y: 240, w: 96, h: 36, title: '① 当轮问法', note: '原话·改写后' },
  { key: 'emb', x: 148, y: 204, w: 104, h: 36, title: '② 查询向量化', note: 'embedding 模型' },
  { key: 'vec', x: 284, y: 204, w: 140, h: 36, title: '③ 向量召回', note: '语义·分数门禁' },
  { key: 'tok', x: 148, y: 278, w: 104, h: 36, title: '④ jieba 分词', note: '领域词·停用词' },
  { key: 'bm', x: 284, y: 278, w: 140, h: 36, title: '⑤ BM25 召回', note: '关键词·补专名' },
  { key: 'rrf', x: 482, y: 236, w: 124, h: 36, title: '⑥ RRF 融合', note: '宽召回 20 条' },
  { key: 'rr', x: 636, y: 236, w: 136, h: 36, title: '⑦ 重排精排', model: 'rerank' },
  { key: 'top', x: 800, y: 236, w: 140, h: 36, title: '⑧ top_k 候选块', note: '仅 approved→判官' },
]

const ragArrows = [
  `M120 258 L134 258 L134 222 L145 222`,        // 当轮问法 → 查询向量化
  `M120 258 L134 258 L134 296 L145 296`,        // 当轮问法 → jieba 分词
  `M252 222 L281 222`,                          // 向量化 → 向量召回
  `M252 296 L281 296`,                          // 分词 → BM25 召回
  `M424 222 H456 V245 H479`,                    // 向量召回 → RRF
  `M424 296 H456 V263 H479`,                    // BM25 召回 → RRF
  `M606 254 L633 254`,                          // RRF → 重排
  `M772 254 L797 254`,                          // 重排 → top_k
]

// 精排旁路：rerank 关闭或调用失败时，RRF 结果直接进 top_k
const rerankBypass = 'M544 272 L544 302 L870 302 L870 275'
const BYPASS_LABEL_X = (544 + 870) / 2
const BYPASS_LABEL_Y = 318

// SVG 的 text 既不换行也不出省略号，节点又只有 96px 宽，
// 所以显式截断（模型名允许自定义输入，可能很长），否则会横穿出节点框。
const shortModel = (m) => {
  const s = String(m || '—')
  return s.length > 14 ? s.slice(0, 13) + '…' : s
}

const domain = ref('goose')
const optionsByNode = ref({})   // node -> [可选模型]（后端按节点给，避免选到类型不符的）
const models = ref({})          // node -> { model_name, source }
const draft = ref(draftBlank())
const loading = ref(false)
const saving = ref(null)        // 正在保存的节点名
const testing = ref(testingBlank())
const testResult = ref(nodeBlank())

const current = (node) => models.value[node]?.model_name || '—'
const sourceLabel = (node) =>
  ({ db: '自定义', yaml: '配置文件', default: '默认' })[models.value[node]?.source] || '默认'
const sourceTone = (node) => (models.value[node]?.source === 'db' ? 'ok' : 'muted')

const clearTest = (node) => { testResult.value[node] = null }

// 该节点的可选模型。后端按节点给清单（如 omni 只能出现在 vision、rerank 只能是重排模型），
// 取不到时退回空数组 —— el-select 仍允许手输，保存前的连通性测试会兜住。
const optionsFor = (node) => optionsByNode.value[node] || []

const load = async () => {
  loading.value = true
  try {
    if (!Object.keys(optionsByNode.value).length) {
      const opt = await fetchModelOptions()
      optionsByNode.value = opt.by_node || {}
      // 兜底：老后端只返回扁平 options 时，所有节点共用同一份清单
      if (!Object.keys(optionsByNode.value).length && opt.options) {
        optionsByNode.value = Object.fromEntries(ALL_NODES.map((n) => [n, opt.options]))
      }
    }
    const r = await fetchModels(domain.value)
    models.value = {}
    draft.value = draftBlank()
    for (const nd of r.nodes || []) {
      if (!ALL_NODES.includes(nd.node)) continue
      models.value[nd.node] = nd
      draft.value[nd.node] = nd.model_name
    }
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    loading.value = false
  }
}

const switchDomain = (key) => {
  if (domain.value === key) return
  domain.value = key
  testResult.value = nodeBlank()
  load()
}

const test = async (node) => {
  if (!draft.value[node]) return
  testing.value[node] = true
  testResult.value[node] = null
  try {
    const r = await testModel(draft.value[node])
    testResult.value[node] = { ok: !!r.ok }
  } catch (e) {
    testResult.value[node] = { ok: false }
  } finally {
    testing.value[node] = false
  }
}

const save = async (node) => {
  if (!draft.value[node]) return
  saving.value = node
  try {
    await saveModels(domain.value, [
      { domain: domain.value, node, model_name: draft.value[node], temperature: 0.7 },
    ])
    ElMessage.success(`${nodeDefs.find((n) => n.node === node).title} 已切换为 ${draft.value[node]}`)
    await load()                    // 回读生效值，source 变 db
  } catch (e) {
    ElMessage.error(e.message)
  } finally {
    saving.value = null
  }
}

onMounted(load)
</script>

<style scoped>

/* ---- 问答状态机 ---- */
.flow-card {
  padding: 20px 22px;
  border: 1px solid var(--line);
  border-radius: var(--radius-md);
  background: var(--card);
  box-shadow: var(--shadow-sm);
}

.flow-head h3 {
  margin: 0;
  font-size: 1.02rem;
  font-weight: 650;
  color: var(--ink);
}

.flow-head p {
  margin: 4px 0 0;
  font-size: .8rem;
  line-height: 1.5;
  color: var(--muted);
}

/* 窄屏横向滚动，而不是把整张图缩成蚂蚁字 */
.flow-diagram {
  margin-top: 16px;
  overflow-x: auto;
}

.flow-svg {
  display: block;
  width: 100%;
  min-width: 900px;
  height: auto;
}

.fs-box {
  fill: var(--side);
  stroke: var(--line);
  stroke-width: 1;
}

/* 主色描边 = 该节点消耗一个可配置的模型 */
.fs-box.is-model {
  fill: var(--card);
  stroke: var(--accent-line);
}

/* 虚线框 = 按条件才走的旁路（联网兜底 / 改写问法） */
.fs-box.is-side {
  fill: var(--warn-soft);
  stroke: var(--warn-line);
  stroke-dasharray: 3 3;
}

.fs-title { font-size: 12px; font-weight: 600; fill: var(--ink); }
.fs-model {
  font-size: 8.5px;
  fill: var(--accent);
  font-family: ui-monospace, Consolas, "Courier New", monospace;
}
.fs-note { font-size: 9px; fill: var(--muted); }
.fs-edge { font-size: 9px; fill: var(--faint); }

/* —— RAG 展开面板：一眼能看出「检索一个节点里其实跑了 8 步」 —— */
.fs-panel {
  fill: var(--accent-fog);
  stroke: var(--accent-line);
  stroke-dasharray: 5 4;
}

.fs-panel-title {
  font-size: 12.5px;
  font-weight: 650;
  fill: var(--accent);
}

.fs-panel-hint {
  font-size: 9px;
  fill: var(--faint);
  font-family: ui-monospace, Consolas, "Courier New", monospace;
}

.fs-rag-title { font-size: 11.5px; font-weight: 600; fill: var(--ink); }
.fs-rag-note { font-size: 9px; fill: var(--muted); }
.fs-rag-model {
  font-size: 9px;
  fill: var(--accent);
  font-family: ui-monospace, Consolas, "Courier New", monospace;
}

.fs-link {
  fill: none;
  stroke: var(--accent-line);
  stroke-width: 1.5;
}

.fs-link-dash {
  stroke: var(--warn-line);
  stroke-dasharray: 4 3;
}

.fs-link-loop {
  stroke: var(--warn-line);
}

.fs-link-thin { stroke-width: 1.2; }

/* 下钻线：主干 → 节点内部，用主色虚线区别于回环 */
.fs-link-drill {
  stroke: var(--accent-line);
  stroke-width: 1.2;
  stroke-dasharray: 4 3;
}

/* 精排旁路：更弱的点线，表示"降级路径"而非主流程 */
.fs-link-bypass {
  stroke: var(--faint);
  stroke-width: 1;
  stroke-dasharray: 2 3;
}

.flow-legend {
  display: flex;
  flex-wrap: wrap;
  gap: 8px 18px;
  margin-top: 12px;
  font-size: .74rem;
  color: var(--muted);
}

.flow-legend span {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.lg {
  width: 14px;
  height: 10px;
  border: 1px solid var(--line);
  border-radius: 3px;
  background: var(--side);
}

.lg-model { border-color: var(--accent-line); background: var(--card); }
.lg-side { border-color: var(--warn-line); background: var(--warn-soft); border-style: dashed; }
.lg-panel { border-color: var(--accent-line); background: var(--accent-fog); border-style: dashed; }

.lg-flow {
  width: 16px;
  height: 0;
  border: 0;
  border-top: 1.5px solid var(--accent-line);
  border-radius: 0;
}

.lg-branch {
  width: 16px;
  height: 0;
  border: 0;
  border-top: 1.5px dashed var(--warn-line);
  border-radius: 0;
}

.flow-note {
  margin: 10px 0 0;
  font-size: .74rem;
  line-height: 1.6;
  color: var(--faint);
}

.models-view {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  height: 100%;
  padding: 26px 34px 40px;
  box-sizing: border-box;
  overflow-y: auto;
  background: var(--bg);
}

.node-cards {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(360px, 1fr));
  gap: var(--sp-4);
  align-items: start;
}

.node-card {
  display: flex;
  flex-direction: column;
  gap: var(--sp-4);
  padding: 22px 22px 18px;
  border: 1px solid var(--line);
  border-radius: var(--radius);
  background: var(--card);
  box-shadow: var(--shadow-sm);
  transition: box-shadow .18s ease, border-color .18s ease;
}

.node-card:hover {
  box-shadow: var(--shadow);
  border-color: var(--accent-line);
}

.node-head {
  display: flex;
  align-items: flex-start;
  gap: var(--sp-3);
}

.node-icon {
  display: grid;
  place-items: center;
  width: 42px;
  height: 42px;
  flex: none;
  border-radius: var(--radius-md);
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 1.2rem;
}

.node-title {
  flex: 1;
  min-width: 0;
}

.node-title h3 {
  margin: 0;
  font-size: 1.02rem;
  font-weight: 650;
  color: var(--ink);
}

.node-title p {
  margin: 4px 0 0;
  font-size: .8rem;
  line-height: 1.5;
  color: var(--muted);
}

.node-body {
  display: flex;
  gap: var(--sp-2);
}

.model-select {
  flex: 1;
  min-width: 0;
}

.node-foot {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--sp-2);
  padding-top: 2px;
  font-size: .8rem;
  color: var(--muted);
}

.node-foot b {
  color: var(--ink);
  font-weight: 600;
}

.test-result.ok { color: var(--ok); }
.test-result.bad { color: var(--danger); }

.hint {
  margin: 0;
  font-size: .76rem;
  color: var(--faint);
}
</style>

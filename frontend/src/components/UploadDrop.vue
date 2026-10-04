<template>
  <!-- 拖拽上传区：不做传统「上传」按钮，文件直接拖进来就投。
       拖入高亮 / 悬停轻微上浮 / 选中即触发 file 事件，父组件负责真正发请求。 -->
  <div
    class="drop"
    :class="{ over: isOver, busy, compact }"
    @click="!busy && input?.click()"
    @dragenter.prevent="isOver = true"
    @dragover.prevent="isOver = true"
    @dragleave.prevent="isOver = false"
    @drop.prevent="onDrop"
  >
    <div class="drop-icon">
      <el-icon :size="compact ? 20 : 26"><UploadFilled /></el-icon>
    </div>
    <div class="drop-text">
      <p class="drop-title">
        <template v-if="busy">{{ busyText }}</template>
        <template v-else-if="isOver">松手即上传</template>
        <template v-else>把文件拖到这里，或<span class="link">点击选择</span></template>
      </p>
      <p class="drop-hint">{{ hint }}</p>
    </div>
    <input ref="input" type="file" :accept="accept" hidden @change="onPick" />
  </div>
</template>

<script setup>
// 通用拖拽上传区 — 知识库上传 / 用户投稿复用。
import { ref } from 'vue'
import { UploadFilled } from '@element-plus/icons-vue'

const props = defineProps({
  accept: { type: String, default: '.md,.txt,.docx,.pdf' },
  hint: { type: String, default: '支持 md / txt / docx / pdf，单个不超过 300MB' },
  busy: Boolean,
  busyText: { type: String, default: '正在解析…' },
  compact: Boolean,
})
const emit = defineEmits(['file'])

const input = ref(null)
const isOver = ref(false)

const emitFile = (f) => {
  if (!f) return
  emit('file', f)
}

const onDrop = (e) => {
  isOver.value = false
  if (props.busy) return
  emitFile(e.dataTransfer?.files?.[0])
}

const onPick = (e) => {
  const f = e.target.files?.[0]
  e.target.value = ''      // 清掉选择状态，同一文件可再次上传
  emitFile(f)
}
</script>

<style scoped>
.drop {
  display: flex;
  align-items: center;
  gap: 14px;
  padding: 22px 24px;
  border: 1.5px dashed var(--line);
  border-radius: var(--radius);
  background: var(--card);
  cursor: pointer;
  transition: border-color .18s, background .18s, transform .18s, box-shadow .18s;
}

.drop:hover {
  border-color: var(--accent-line);
  box-shadow: var(--shadow-sm);
  transform: translateY(-1px);
}

.drop.over {
  border-color: var(--accent);
  background: var(--accent-soft);
  transform: translateY(-1px);
}

.drop.busy {
  cursor: progress;
  opacity: .75;
  transform: none;
}

.drop.compact {
  padding: 14px 18px;
}

.drop-icon {
  display: grid;
  place-items: center;
  width: 46px;
  height: 46px;
  flex: 0 0 auto;
  border-radius: 12px;
  background: var(--accent-soft);
  color: var(--accent);
}

.compact .drop-icon {
  width: 38px;
  height: 38px;
  border-radius: 10px;
}

.drop-text {
  min-width: 0;
}

.drop-title {
  margin: 0;
  font-size: .92rem;
  color: var(--ink);
}

.drop-hint {
  margin: 4px 0 0;
  font-size: .78rem;
  color: var(--faint);
}

.link {
  color: var(--accent);
}

.drop.busy .drop-title {
  color: var(--accent);
}
</style>

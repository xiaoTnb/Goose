<template>
  <header class="page-head">
    <div class="head-left">
      <h2>{{ title }}</h2>
      <p v-if="sub" class="head-sub">{{ sub }}</p>
    </div>
    <div v-if="$slots.default" class="head-right"><slot /></div>
  </header>
</template>

<script setup>
// 管理页通用页头：标题 + 副文案 + 右侧操作区（slot）。
// 四个管理视图此前各抄一份 .page-head/.head-sub，样式唯一出处收到这里。
defineProps({
  title: { type: String, default: '' },
  sub: { type: String, default: '' },
})
</script>

<style scoped>
.page-head {
  display: flex;
  align-items: flex-start;
  justify-content: space-between;
  gap: var(--sp-4);
  flex-wrap: wrap;
  padding-bottom: var(--sp-4);
  border-bottom: 1px solid var(--line);
}

.head-left h2 {
  margin: 0;
  font-size: clamp(1.3rem, 2vw, 1.65rem);
  font-weight: 720;
  letter-spacing: -.025em;
  color: var(--ink);
}

.head-sub {
  margin: 7px 0 0;
  font-size: .84rem;
  color: var(--muted);
  max-width: 76ch;
}

.head-right {
  display: flex;
  align-items: center;
  gap: 10px;
}
</style>

<template>
  <span class="pill" :class="tone">{{ text }}</span>
</template>

<script setup>
// 状态徽章：tone 决定语义配色，全站唯一出处。
defineProps({
  text: { type: String, default: '' },
  tone: { type: String, default: 'muted' },   // ok | warn | danger | muted | admin
})
</script>

<style scoped>
.pill {
  display: inline-block;
  padding: 3px 10px;
  border-radius: var(--radius-pill);
  font-size: var(--fs-xs);
  text-align: center;
  white-space: nowrap;
}

.pill.ok { background: var(--ok-soft); color: var(--ok); }
.pill.warn { background: var(--warn-soft); color: var(--warn); }
.pill.danger { background: var(--danger-soft); color: var(--danger); }
.pill.muted { background: var(--line-soft); color: var(--muted); }
.pill.admin { background: var(--accent-soft); color: var(--accent); }
</style>

<template>
  <div class="app-shell" :class="{ 'is-sidebar-open': sidebarOpen }">
    <button
      class="app-shell__menu"
      type="button"
      :aria-label="menuLabel"
      :aria-expanded="String(sidebarOpen)"
      @click="$emit('update:sidebarOpen', true)"
    >
      <span aria-hidden="true">☰</span>
    </button>

    <button
      v-if="sidebarOpen"
      class="app-shell__scrim"
      type="button"
      aria-label="关闭侧栏"
      @click="$emit('update:sidebarOpen', false)"
    />

    <aside class="app-shell__sidebar" aria-label="应用导航">
      <slot name="sidebar" />
    </aside>

    <main class="app-shell__main">
      <slot />
    </main>
  </div>
</template>

<script setup>
defineProps({
  sidebarOpen: { type: Boolean, default: false },
  menuLabel: { type: String, default: '打开导航' },
})

defineEmits(['update:sidebarOpen'])
</script>

<style scoped>
.app-shell {
  display: grid;
  grid-template-columns: var(--sidebar-width) minmax(0, 1fr);
  min-height: 100dvh;
  height: 100%;
  overflow: hidden;
  isolation: isolate;
  background: var(--card);
}

.app-shell__sidebar,
.app-shell__main {
  min-width: 0;
  min-height: 0;
  overflow: hidden;
}

.app-shell__main {
  display: flex;
}

.app-shell__menu,
.app-shell__scrim {
  display: none;
}

@media (max-width: 1024px) {
  .app-shell {
    grid-template-columns: minmax(0, 1fr);
  }

  .app-shell__sidebar {
    position: fixed;
    inset: 0 auto 0 0;
    z-index: 30;
    width: min(88vw, 320px);
    transform: translateX(-100%);
    transition: transform .22s ease;
    box-shadow: 0 0 40px rgba(15, 23, 42, .18);
  }

  .app-shell.is-sidebar-open .app-shell__sidebar {
    transform: translateX(0);
  }

  .app-shell__menu {
    display: grid;
    position: fixed;
    z-index: 25;
    top: var(--sp-3);
    left: var(--sp-3);
    width: 36px;
    height: 36px;
    place-items: center;
    border: 1px solid var(--line);
    border-radius: var(--radius-sm);
    background: var(--card);
    color: var(--ink-2);
    box-shadow: var(--shadow-sm);
    cursor: pointer;
  }

  .app-shell__scrim {
    display: block;
    position: fixed;
    z-index: 28;
    inset: 0;
    border: 0;
    background: rgba(15, 23, 42, .32);
    cursor: pointer;
  }
}
</style>

<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import { useTraceHeader } from '../composables/useTraceHeader'
import { useBoundedTrace } from '../composables/useBoundedTrace'

const { t } = useI18n()
const route = useRoute()
// The shell zeroes its own padding for a `fixedViewport` child route and, above
// the bounded threshold, stops scrolling — so this shell re-adds the padding at
// every width and becomes the column that hands the child the leftover height.
const bounded = useBoundedTrace()
const fixedChild = computed(() => !!route.meta.fixedViewport)
// A detail route is not a peer of the tabs: the strip would only offer ways to
// leave it, at the cost of a line the view spends on the session's own facts.
const showTabs = computed(() => !route.meta.hideTraceTabs)
const header = useTraceHeader()

const tabs = [
  { path: '/trace/sessions', key: 'sessions', countKey: 'tabCount' },
  { path: '/trace/triggers', key: 'triggers' },
  { path: '/trace/skill-reads', key: 'skill_reads' },
  { path: '/trace/mcp-calls', key: 'mcp_calls' },
  { path: '/trace/ingest-errors', key: 'ingest_errors' },
]

function isActive(path) {
  return route.path.startsWith(path)
}

// A tab's count only means anything while that tab is the one publishing it.
function tabCount(tab) {
  if (!tab.countKey || !isActive(tab.path)) return null
  const n = header.value?.[tab.countKey]
  return Number.isFinite(n) ? n : null
}
</script>

<template>
  <div :class="{ 'trace-shell-fixed': fixedChild, 'trace-shell-bounded': fixedChild && bounded }">
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('sessions.trace_view.eyebrow') }}</div>
        <h1 class="page-title">
          {{ t('sessions.trace_view.title') }}
          <Button
            v-if="header?.activeCount && header.onActivePill"
            variant="ghost"
            size="sm"
            class="live-pill live-pill--button focus-visible:outline-2 focus-visible:outline-blue-500"
            :class="{ 'live-pill--on': header.activePillOn }"
            :aria-pressed="Boolean(header.activePillOn)"
            :title="header.activePillOn ? t('sessions.trace_view.pill_off') : t('sessions.trace_view.pill_on')"
            @click="header.onActivePill()"
          >
            <span class="live-pill__dot" aria-hidden="true"></span>
            {{ t('sessions.trace_view.active_now', { n: header.activeCount }) }}
          </Button>
          <span v-else-if="header?.activeCount" class="live-pill">
            <span class="live-pill__dot" aria-hidden="true"></span>
            {{ t('sessions.trace_view.active_now', { n: header.activeCount }) }}
          </span>
        </h1>
        <p class="page-subtitle">{{ t('sessions.trace_view.subtitle') }}</p>
      </div>
      <div v-if="header?.onRefresh" class="page-actions">
        <Button
          class="quiet-btn"
          :aria-label="t('sessions.trace_view.refresh_aria')"
          :disabled="header.refreshing"
          @click="header.onRefresh()"
        >
          <Icon name="refresh-cw" :size="14" :class="{ 'quiet-btn__spin': header.refreshing }" />
          {{ header.refreshing ? t('common.status.refreshing') : t('common.actions.refresh') }}
        </Button>
      </div>
    </header>

    <div v-if="showTabs" class="segmented mb-6">
      <router-link
        v-for="tab in tabs"
        :key="tab.path"
        :to="tab.path"
        class="segmented-item focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ 'is-active': isActive(tab.path) }"
      >
        {{ t(`sessions.trace_view.tabs.${tab.key}`) }}
        <span v-if="tabCount(tab) != null" class="segmented-item__count">{{ tabCount(tab) }}</span>
      </router-link>
    </div>

    <!-- Key the child by path so navigating between two same-route URLs
         (e.g. session A → session B, or a "view run" / "launched from
         session" jump) remounts the view and reloads its data — otherwise
         Vue reuses the instance, onMounted never re-fires, and the URL
         changes while the content stays stale. Query-only changes (the
         ?span= deep-link) keep the same path, so they still update in
         place via SessionTraceView's own query watcher. -->
    <router-view v-slot="{ Component }">
      <component :is="Component" :key="$route.path" />
    </router-view>
  </div>
</template>

<style scoped>
.trace-shell-fixed { padding: 1.5rem 2rem; }
@media (max-width: 767px) {
  .trace-shell-fixed { padding: 1rem; }
}
/* Every link in the chain needs `min-height: 0`, or the child's inner scroll
   region grows to its content and hands the scroll back to a shell that can no
   longer take it. */
.trace-shell-bounded {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}
.trace-shell-bounded > * { flex-shrink: 0; }
/* Bounded, this chrome can never scroll away again, and a title + subtitle
   parked permanently over the transcript costs more height than it informs —
   the sidebar and the session header's own back link still say where you are. */
.trace-shell-bounded > .page-header { display: none; }
.trace-shell-bounded > *:last-child { flex: 1 1 auto; min-height: 0; }

/* Refresh belongs beside the title, not baseline-aligned with the wrapped
   subtitle two lines below it. */
.page-header { align-items: flex-start; }
.page-actions { margin-top: 1.125rem; }

.live-pill {
  align-items: center;
  background: var(--color-emerald-50);
  border: 1px solid var(--color-emerald-200);
  border-radius: 9999px;
  color: var(--color-emerald-700);
  display: inline-flex;
  font-size: 0.6875rem;
  font-weight: 700;
  gap: 0.375rem;
  letter-spacing: 0;
  padding: 0.125rem 0.5625rem;
}
.live-pill--button { height: auto; min-height: 0; line-height: inherit; }
.live-pill--button:hover { border-color: var(--color-emerald-500); }
.live-pill--on {
  background: var(--color-emerald-700);
  border-color: var(--color-emerald-700);
  color: var(--color-emerald-50);
}
.live-pill--on .live-pill__dot { background: var(--color-emerald-50); }
.live-pill__dot {
  background: var(--color-emerald-500);
  border-radius: 9999px;
  height: 0.375rem;
  width: 0.375rem;
  animation: live-pulse 2s ease-in-out infinite;
}
@keyframes live-pulse {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.35; }
}
@media (prefers-reduced-motion: reduce) {
  .live-pill__dot { animation: none; }
}

.quiet-btn {
  align-items: center;
  background: var(--color-surface);
  border: 1px solid var(--color-border);
  border-radius: 0.5625rem;
  color: var(--color-fg-muted);
  cursor: pointer;
  display: inline-flex;
  font-size: 0.78125rem;
  font-weight: 600;
  gap: 0.4375rem;
  height: 2.125rem;
  padding: 0 0.875rem;
  transition: border-color 0.15s ease, color 0.15s ease;
}
.quiet-btn:hover:not(:disabled) {
  border-color: var(--color-border-strong);
  color: var(--color-fg);
}
.quiet-btn:disabled { cursor: progress; opacity: 0.7; }
.quiet-btn:focus-visible { outline: 2px solid var(--color-ring); outline-offset: 2px; }
.quiet-btn__spin { animation: quiet-spin 0.9s linear infinite; }
@keyframes quiet-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
  .quiet-btn__spin { animation: none; }
}
</style>

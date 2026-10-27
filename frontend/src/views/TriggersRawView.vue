<script setup>
import { computed, onMounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import CursorControls from '../components/CursorControls.vue'
import Button from '../components/ui/Button.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'
import { useCursor } from '../composables/useCursor'
import { useStickyHeader } from '../composables/useStickyHeader'
import { shortTraceId } from '../utils/traceFormatters.js'

const route = useRoute()
const router = useRouter()
const { flash } = useFlash()
const { confirm } = useConfirm()
const { t } = useI18n()

const {
  items, extras, loading, loadingMore, hasNext,
  load, loadMore,
} = useCursor({
  path: '/triggers',
  size: 100,
  buildQuery: () => ({
    rule: route.query.rule,
    session: route.query.session,
    triggered: route.query.triggered,
  }),
})

const { stickyHeaderEl, stickyHeaderHeight } = useStickyHeader(loading)

const ruleFilter = computed(() => extras.value.rule_filter || null)
const sessionFilter = computed(() => extras.value.session_filter || null)
const onlyTriggered = computed(() => !!extras.value.only_triggered)
const stats = computed(() => extras.value.stats || [])
const sessions = computed(() => extras.value.sessions || [])

onMounted(load)
watch(() => route.query, load)

function filterBy(key, value) {
  const q = { ...route.query }
  if (value) { q[key] = value } else { delete q[key] }
  router.push({ query: q })
}

function clearFilters() { router.push({ query: {} }) }

async function resetTriggers() {
  const scope = ruleFilter.value ? `rule=${ruleFilter.value}`
    : sessionFilter.value ? `session=${shortTraceId(sessionFilter.value)}`
    : t('misc.triggers_raw_view.scope_all')
  const ok = await confirm(
    t('misc.triggers_raw_view.reset_title'),
    t('misc.triggers_raw_view.reset_message', { scope }),
    true,
  )
  if (!ok) return
  const body = {}
  if (ruleFilter.value) body.rule = ruleFilter.value
  if (sessionFilter.value) body.session = sessionFilter.value
  const result = await api.post('/triggers/reset', body)
  if (!result.ok) { flash(result.msg || t('misc.triggers_raw_view.reset_failed'), 'error'); return }
  flash(result.msg)
  await load()
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('misc.triggers_raw_view.loading') }}</div>
  <div
    v-else
    class="sticky-page-root"
    :style="{ '--regin-trace-header-h': stickyHeaderHeight ? stickyHeaderHeight + 'px' : '0px' }"
  >
    <!-- Sticky page header: subtitle + filter toolbar pin to the top of
         `.content-scroll` so filter context stays visible while scrolling
         the long Recent events table below. Negative margins extend the
         opaque background to the content card edges; `top: -1rem` (mobile)
         / `-1.5rem` (desktop) covers `.content-scroll`'s padding-top. -->
    <div
      ref="stickyHeaderEl"
      class="sticky -top-4 lg:-top-6 z-20 bg-white -mx-4 -mt-4 px-4 pt-4 lg:-mx-8 lg:-mt-6 lg:px-8 lg:pt-6 pb-3 mb-4 border-b border-slate-200 shadow-[0_2px_4px_-2px_rgba(15,23,42,0.06)]"
    >
    <i18n-t keypath="misc.triggers_raw_view.subtitle" tag="p" class="page-subtitle mb-4" scope="global">
      <template #matches><strong>{{ t('misc.triggers_raw_view.matches_gt_zero') }}</strong></template>
    </i18n-t>

    <div class="toolbar">
      <span class="toolbar-label">{{ t('misc.triggers_raw_view.filter') }}</span>
      <button type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: !ruleFilter && !onlyTriggered && !sessionFilter }"
        @click="clearFilters">{{ t('misc.triggers_raw_view.all') }}</button>
      <button type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: onlyTriggered }"
        @click="filterBy('triggered', onlyTriggered ? null : '1')">{{ t('misc.triggers_raw_view.triggered_only') }}</button>
      <Badge v-if="ruleFilter" color="yellow">
        {{ t('misc.triggers_raw_view.rule_eq', { rule: ruleFilter }) }}
        <button type="button" class="badge-x focus-visible:outline-2 focus-visible:outline-blue-500"
          :aria-label="t('misc.triggers_raw_view.clear_rule_filter_aria')" @click="filterBy('rule', null)">&times;</button>
      </Badge>
      <Badge v-if="sessionFilter" color="blue">
        {{ t('misc.triggers_raw_view.session_eq', { session: shortTraceId(sessionFilter) }) }}
        <button type="button" class="badge-x focus-visible:outline-2 focus-visible:outline-blue-500"
          :aria-label="t('misc.triggers_raw_view.clear_session_filter_aria')" @click="filterBy('session', null)">&times;</button>
      </Badge>
      <Button variant="danger" size="sm" class="ml-auto" @click="resetTriggers">
        {{ ruleFilter || sessionFilter ? t('misc.triggers_raw_view.reset_filtered') : t('misc.triggers_raw_view.reset_all') }}
      </Button>
    </div>
    </div>
    <!-- /sticky page header -->

    <div class="grid grid-cols-1 md:grid-cols-2 gap-4 mb-6">
      <Card :no-padding="true">
        <div class="card-group-header">
          <h2 class="card-group-title">{{ t('misc.triggers_raw_view.sessions') }} <span class="text-slate-400 font-normal font-mono text-xs ml-1">{{ t('misc.triggers_raw_view.recent_n', { n: 50 }) }}</span></h2>
        </div>
        <div class="overflow-x-auto">
        <table v-if="sessions.length" class="tbl">
          <thead>
            <tr>
              <th>{{ t('misc.triggers_raw_view.col.session') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.checks') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.fired') }}</th>
              <th class="text-right">{{ t('misc.triggers_raw_view.col.rules') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.files') }}</th><th>{{ t('misc.triggers_raw_view.col.plan') }}</th><th>{{ t('misc.triggers_raw_view.col.last') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="s in sessions" :key="s.session_id" :class="{ 'tbl-row-active': sessionFilter === s.session_id }">
              <td>
                <button v-if="s.session_id" type="button"
                  class="table-link bg-transparent border-0 p-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500"
                  @click="filterBy('session', s.session_id)">
                  <code class="cell-code">{{ shortTraceId(s.session_id) }}…</code>
                </button>
                <span v-else class="text-slate-400 text-xs">{{ t('misc.triggers_raw_view.unknown') }}</span>
              </td>
              <td class="text-right font-mono text-xs">{{ s.total }}</td>
              <td class="text-right">
                <Badge v-if="s.fired > 0" color="red" :label="String(s.fired)" />
                <span v-else class="text-slate-400 font-mono text-xs">0</span>
              </td>
              <td class="text-right font-mono text-xs">{{ s.rules }}</td>
              <td class="text-right font-mono text-xs">{{ s.files }}</td>
              <td>
                <router-link v-if="s.plan_filename" :to="`/plans/${s.plan_filename}`"
                  class="table-link focus-visible:outline-2 focus-visible:outline-blue-500"
                  :title="s.plan_filename">
                  <code class="cell-code">{{ s.plan_filename }}</code>
                </router-link>
                <span v-else class="text-slate-300 text-xs">-</span>
              </td>
              <td class="text-slate-400 text-xs">{{ s.last_seen }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">{{ t('misc.triggers_raw_view.no_sessions') }}</p>
        </div>
      </Card>

      <Card :no-padding="true">
        <div class="card-group-header">
          <h2 class="card-group-title">{{ t('misc.triggers_raw_view.per_rule_summary') }}</h2>
        </div>
        <div class="overflow-x-auto">
        <table v-if="stats.length" class="tbl">
          <thead>
            <tr><th>{{ t('misc.triggers_raw_view.col.rule') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.checks') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.fired') }}</th><th>{{ t('misc.triggers_raw_view.col.last_seen') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="s in stats" :key="s.rule_id">
              <td>
                <button type="button"
                  class="table-link bg-transparent border-0 p-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500"
                  @click="filterBy('rule', s.rule_id)">
                  <code class="cell-code">{{ s.rule_id }}</code>
                </button>
              </td>
              <td class="text-right font-mono text-xs">{{ s.total }}</td>
              <td class="text-right">
                <Badge v-if="s.fired > 0" color="red" :label="String(s.fired)" />
                <span v-else class="text-slate-400 font-mono text-xs">0</span>
              </td>
              <td class="text-slate-400 text-xs">{{ s.last_seen }}</td>
            </tr>
          </tbody>
        </table>
        <p v-else class="empty-state">{{ t('misc.triggers_raw_view.no_trace_logs') }}</p>
        </div>
      </Card>
    </div>

    <Card :no-padding="true">
      <div class="card-group-header">
        <h2 class="card-group-title">{{ t('misc.triggers_raw_view.recent_events') }}</h2>
      </div>
      <div class="overflow-x-auto">
      <table v-if="items.length" class="tbl hidden sm:table">
        <thead>
          <tr>
            <th>{{ t('misc.triggers_raw_view.col.when') }}</th><th>{{ t('misc.triggers_raw_view.col.rule') }}</th><th class="text-right">{{ t('misc.triggers_raw_view.col.matches') }}</th><th>{{ t('misc.triggers_raw_view.col.severity') }}</th>
            <th>{{ t('misc.triggers_raw_view.col.file') }}</th><th>{{ t('misc.triggers_raw_view.col.repo') }}</th><th>{{ t('misc.triggers_raw_view.col.session') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in items" :key="r.id" :class="{ 'tbl-row-fired': r.triggered }">
            <td class="text-slate-400 text-xs whitespace-nowrap">{{ r.checked_at }}</td>
            <td>
              <button type="button"
                class="table-link bg-transparent border-0 p-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500"
                @click="filterBy('rule', r.rule_id)">
                <code class="cell-code">{{ r.rule_id }}</code>
              </button>
            </td>
            <td class="text-right">
              <Badge v-if="r.triggered" color="red" :label="String(r.match_count)" />
              <span v-else class="text-slate-400 font-mono text-xs">0</span>
            </td>
            <td class="text-xs">{{ r.severity || '' }}</td>
            <td class="max-w-xs"><code class="cell-code block truncate" :title="r.file_path">{{ r.file_path }}</code></td>
            <td class="text-xs text-slate-500">{{ r.repo || '' }}</td>
            <td>
              <button v-if="r.session_id" type="button"
                class="table-link bg-transparent border-0 p-0 cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500"
                @click="filterBy('session', r.session_id)">
                <code class="cell-code">{{ shortTraceId(r.session_id) }}</code>
              </button>
              <span v-else class="text-slate-300">-</span>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
      <p v-if="!items.length" class="empty-state">{{ t('misc.triggers_raw_view.no_events_match') }}</p>
      <CursorControls
        v-if="items.length"
        :count="items.length"
        :has-next="hasNext"
        :loading-more="loadingMore"
        :label="t('common.cursor_controls.events')"
        @load-more="loadMore"
      />
    </Card>
  </div>
</template>

<style scoped>
.tbl-row-fired { background: rgba(254, 226, 226, 0.4); }

/* Make each table's column header pin under the sticky page header
   while scrolling. Card defaults to overflow-x-auto which would trap
   the sticky inside the card; override to visible so sticky resolves
   to `.content-scroll`. Subtract the .content-scroll padding-top
   (1rem / 1.5rem) so the thead sits flush with the page header's
   bottom edge. */
.sticky-page-root :deep(.card) {
  overflow: visible !important;
}
/* `top: 0`, not the page-header height: each table sits in its own
   `.overflow-x-auto` wrapper, and `overflow-x: auto` forces `overflow-y`
   to `auto` too — so that wrapper, not `.content-scroll`, is the sticky
   scrollport. Offsetting by the page header parked the header
   `--regin-trace-header-h - 1rem` (98px) *below* its own thead, on top of
   the first body rows. Measured drift was 98-128px at every viewport, so
   the header never actually pinned to the page header; it only overlapped
   content.

   Widening the override to the wrapper would resolve sticky against
   `.content-scroll` and make the offset correct, but it also removes the
   horizontal scroller: measured 155px of page overflow at 1024px and
   411px at 768px. Correct rendering with no pinning beats pinning that
   never worked plus overflow. */
.sticky-page-root :deep(.tbl > thead > tr > th) {
  position: sticky;
  top: 0;
  z-index: 5;
  background: var(--color-slate-50);
}
</style>

<script setup>
import { ref, computed, onBeforeUnmount, onMounted, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import CursorControls from '../components/CursorControls.vue'
import NewSessionButton from '../components/live/NewSessionButton.vue'
import { terminalLaunchRoute } from '../utils/launchTarget.js'
import SessionActiveFilters from '../components/sessions/SessionActiveFilters.vue'
import SessionCard from '../components/sessions/SessionCard.vue'
import SessionListRow from '../components/sessions/SessionListRow.vue'
import SessionToolbar from '../components/sessions/SessionToolbar.vue'
import Button from '../components/ui/Button.vue'
import Checkbox from '../components/ui/Checkbox.vue'
import { useConfirm } from '../composables/useConfirm'
import { useFlash } from '../composables/useFlash'
import { useLiveShutdown } from '../composables/useLiveShutdown'
import { useSessionGrouping } from '../composables/useSessionGrouping'
import { useSessionSelection } from '../composables/useSessionSelection'
import { useSessionTags } from '../composables/useSessionTags'
import {
  useSessionListQuery,
  KIND_OPTIONS, RANGE_OPTIONS, SCOPE_OPTIONS,
} from '../composables/useSessionListQuery'
import { useStickyHeader } from '../composables/useStickyHeader'
import { useTraceHeaderPublisher } from '../composables/useTraceHeader'
import { sessionLivenessWithClock } from '../utils/sessionActivity.js'
import {
  ACTIVE_STATUSES, STATUS_ORDER, isActiveRowStatus, statusMeta,
} from '../utils/sessionStatus.js'
import { rowTitleFull, titlePreview } from '../utils/sessionRowFormat.js'
import { shortTraceId } from '../utils/traceFormatters.js'
import { translateOr } from '../i18n/instance.js'

const i18n = useI18n()
const { t } = i18n
const { confirm } = useConfirm()
const { flash } = useFlash()
const { probe, probeAll, singleWarning, batchWarning, shutdownAll, failureWarning }
  = useLiveShutdown()

const query = useSessionListQuery()
const {
  items: sessions, loading, loadingMore, hasNext, load, loadMore,
  serverClock, tagCounts, repoCounts, totalCount, activeCount, builtinTags,
  filterCount, searchInput, activeSearch, traceIdInput, searchScope,
  kind, statusFilter, range, tagFilter, repoFilter, statusCounts, activeStatusesOn,
  customStart, customEnd, rangeLabel, activeFilters, hiddenRunCount, runsShown,
  hiddenEmptyCount, emptyShown, featureFilter, featureRow,
} = query

const { customTags, loadCustomTags, patchRowTags, addTag, removeTag } = useSessionTags()
const repoOptions = ref([])

// Starting a session from the list, in a worktree or in the repo as it stands.
// It goes to /live rather than the trace: a run that was just launched has
// nothing to read yet, and everything it will ask for — a permission, an
// AskUserQuestion, the first follow-up — is answered there.
const router = useRouter()

function onLaunched(launched) {
  if (launched.traceId) router.push(terminalLaunchRoute(launched) || `/live/${launched.traceId}`)
}

// Resolved the same way each row's own chip is, so the group header and the
// facet count cannot disagree with the word beside them.
const isActive = (s) => isActiveRowStatus(s, sessionLivenessWithClock(s, serverClock.value))
const { mode: groupMode, groups } = useSessionGrouping(sessions, isActive)
const visibleIds = computed(() => groups.value.flatMap(g => g.rows.map(s => s.trace_id)))
const {
  selectedIds, selectionCount, allSelected, selectedRows,
  toggleOne, toggleSelectAll, clearSelection, pruneSelection,
} = useSessionSelection(sessions, visibleIds)

// Every status chip carries its word and glyph from STATES and its count from
// the server's facet — no status word is spelled here.
const statusOptions = computed(() => STATUS_ORDER.map(key => ({
  value: key,
  label: statusMeta(key).label,
  glyph: statusMeta(key).glyph,
  count: statusCounts.value[key] ?? 0,
})))

// The server total of the active rows the CURRENT status set lets through —
// `active_count` alone ignores the status facet, so a list narrowed to
// `working` would otherwise read "3 of 8" against a group that can never
// reach 8.
const activeInView = computed(() => STATUS_ORDER
  .filter(k => ACTIVE_STATUSES.has(k) && (!statusFilter.value.length || statusFilter.value.includes(k)))
  .reduce((n, k) => n + (statusCounts.value[k] ?? 0), 0))

// Grouping partitions the rows ALREADY LOADED, while the header pill and the
// footer total come from the server over the whole filter set. Once the list
// is truncated those disagree — "92 active now" above "ACTIVE NOW · 14" reads
// as a bug unless the group says which of the two it is counting. The one
// group whose server-side total we actually know is the active one, so name
// it; the rest are disclosed by the footer note below.
function groupCount(group) {
  if (group.key === 'active' && activeInView.value > group.rows.length) {
    return t('sessions.sessions_view.group_count_of', { shown: group.rows.length, total: activeInView.value })
  }
  return String(group.rows.length)
}

// With a search term live, the hidden rows are HITS the user is looking at a
// list without — say so, or the empty result reads as "no matches" when the
// matches are simply folded away.
const runsHiddenLabel = computed(() => {
  const n = hiddenRunCount.value
  return activeSearch.value
    ? t('sessions.sessions_view.runs_hidden_matching', { n }, n)
    : t('sessions.sessions_view.runs_hidden', { n }, n)
})

// Launches that never held a conversation — a `claude` started with no prompt
// aborts ~2s in, leaving session.start/git-status/session.end and nothing else.
// Same wording rule as the runs chip: with a search live these are HITS being
// withheld, so name that rather than let the page read as "no matches".
const emptyHiddenLabel = computed(() => {
  const n = hiddenEmptyCount.value
  return activeSearch.value
    ? t('sessions.sessions_view.empty_hidden_matching', { n }, n)
    : t('sessions.sessions_view.empty_hidden', { n }, n)
})

const footerNote = computed(() => (hasNext.value && groupMode.value !== 'flat'
  ? t('sessions.sessions_view.footer_groups')
  : t('sessions.sessions_view.footer')))

// Facet options: each builtin category, then each custom tag — every entry
// carrying its count for the current filter set.
const tagOptions = computed(() => {
  const opts = builtinTags.value.map(tag => ({
    value: tag.slug,
    label: translateOr(i18n, `sessions.builtin_tags.${tag.slug.replace(/-/g, '_')}`, tag.label),
    count: tagCounts.value[tag.slug] || 0,
  }))
  // `tag.count` from /session-tags is a GLOBAL total; mixing it in as a fallback
  // would let a tag with no sessions in the current window advertise its
  // all-time count and outrank facets that genuinely match. Absent from
  // `tag_counts` means zero for this filter set.
  for (const tag of customTags.value) {
    opts.push({ value: tag.slug, label: `#${tag.slug}`, count: tagCounts.value[tag.slug] ?? 0 })
  }
  return opts
})

// The chip row needs display labels the composable doesn't have; the facet
// options are assembled here, so publish the slug→label map back to it.
watch(tagOptions, (opts) => {
  query.tagLabels.value = Object.fromEntries(opts.map(o => [o.value, o.label]))
}, { immediate: true })

// Derived from the chip set rather than compared to a literal, so the trigger's
// "narrowed" styling can't drift from what `filterCount` counts.
const rangeNarrowed = computed(() => activeFilters.value.some(f => f.key === 'range'))

const deleting = ref(null)   // trace_id currently being deleted
const closing = ref(null)    // trace_id currently being manually closed
const batchDeleting = ref(false)
const batchClosing = ref(false)
const refreshing = ref(false)

// Close has nothing to do to a row that has already ended (naturally or by
// hand), so the batch only ever sends the rest.
const closableSelected = computed(() => selectedRows.value.filter(s => s.status !== 'ended'))
const selectAllTitle = computed(() => (hasNext.value
  ? t('sessions.sessions_view.select_loaded', { n: sessions.value.length })
  : t('sessions.sessions_view.select_all')))

const { stickyHeaderEl, stickyHeaderHeight } = useStickyHeader(loading)

async function reload() {
  await load()
  pruneSelection()
}

async function refresh() {
  refreshing.value = true
  try { await reload() } finally { refreshing.value = false }
}

function runSearch() {
  query.commitSearch()
  reload()
}

// Escape is the universal "never mind". An open popover owns it first — Reka
// closes on Escape and a portalled panel is in the DOM only while open, so
// defer to it rather than dropping the selection out from under the user.
function onEscape(e) {
  if (e.key !== 'Escape' || !selectedIds.value.size) return
  if (document.querySelector('.ds-popover')) return
  clearSelection()
}

function rowLabel(s) {
  return titlePreview(rowTitleFull(s)) || `${shortTraceId(s.trace_id, 12)}...`
}

// `outcome` is 'deleted' | 'closed' — it picks the flash wording.
async function mutate(traceId, spinner, request, outcome) {
  spinner.value = traceId
  try {
    const res = await request()
    if (res.ok === false) {
      flash(t(`sessions.sessions_view.mutate.${outcome}.failed`,
        { msg: res.msg || t('sessions.sessions_view.unknown_error') }), 'error')
      return
    }
    flash(t(`sessions.sessions_view.mutate.${outcome}.done`, { id: shortTraceId(traceId, 12) }))
    await reload()
  } finally {
    spinner.value = null
  }
}

// Only a row that still looks active is worth the round-trip — a settled
// session has no process left to stop.
async function liveState(s) {
  return isActive(s) ? await probe(s.trace_id) : null
}

// Stop the live processes, then let the caller settle the rows regardless: a
// tier that refused leaves exactly the interrupted session a manual close
// exists for, so blocking the trace write would strand the row instead.
async function stopFirst(states) {
  if (!states.length) return
  const failed = await shutdownAll(states)
  if (failed.length) flash(failureWarning(failed), 'error')
}

async function deleteSession(s) {
  const live = await liveState(s)
  let header = ''
  if (live) header = singleWarning(live)
  // Looks active but no tier can reach it: the fallback warning.
  else if (isActive(s)) header = t('sessions.sessions_view.unreachable_active')
  const ok = await confirm(t('sessions.sessions_view.delete_title'), header
    + t('sessions.sessions_view.delete_body', { label: rowLabel(s), id: shortTraceId(s.trace_id, 12) }), true)
  if (!ok) return
  await stopFirst(live ? [live] : [])
  await mutate(s.trace_id, deleting, () => api.del(`/sessions/${s.trace_id}`), 'deleted')
}

async function closeSession(s) {
  const live = await liveState(s)
  // Closing a settled row only relabels it, but closing a live one ends a
  // running process — the confirm has to read as destructive in that case.
  const ok = await confirm(t('sessions.sessions_view.close_title'), (live ? singleWarning(live) : '')
    + t('sessions.sessions_view.close_body', { label: rowLabel(s) }), Boolean(live))
  if (!ok) return
  await stopFirst(live ? [live] : [])
  await mutate(s.trace_id, closing, () => api.post(`/sessions/${s.trace_id}/close`), 'closed')
}

async function batchDelete() {
  const ids = [...selectedIds.value]
  if (!ids.length) return
  const idSet = new Set(ids)
  const activeSel = sessions.value.filter(s => idSet.has(s.trace_id) && isActive(s))
  const live = await probeAll(activeSel.map(s => s.trace_id))
  const stranded = activeSel.length - live.length
  const header = batchWarning(live)
    + (stranded > 0 ? t('sessions.sessions_view.stranded', { n: stranded }) : '')
  const n = ids.length
  const ok = await confirm(t('sessions.sessions_view.batch_delete_title', { n }, n),
    header + t('sessions.sessions_view.batch_delete_body', { n }, n), true)
  if (!ok) return
  await stopFirst(live)
  batchDeleting.value = true
  try {
    const res = await api.post('/sessions/batch-delete', { trace_ids: ids })
    if (res.ok === false) {
      flash(t('sessions.sessions_view.batch_delete_failed', { msg: res.msg || t('sessions.sessions_view.unknown_error') }), 'error')
      return
    }
    clearSelection()
    flash(t('sessions.sessions_view.batch_deleted', { n: res.processed || n }, n))
    await reload()
  } finally {
    batchDeleting.value = false
  }
}

// The batch is "in flight" from the first probe to the reload: the probe and
// the shutdown are both awaits the operator could otherwise click through.
async function confirmBatchClose(targets) {
  const ended = selectionCount.value - targets.length
  const live = await probeAll(targets.filter(isActive).map(s => s.trace_id))
  batchClosing.value = false
  const n = targets.length
  const body = [t('sessions.sessions_view.batch_close_mark', { n }, n)]
  if (ended) body.push(t('sessions.sessions_view.batch_close_skip', { n: ended }))
  body.push(t('sessions.sessions_view.batch_close_kept'))
  const ok = await confirm(t('sessions.sessions_view.batch_close_title', { n }, n),
    batchWarning(live) + body.join(' '), live.length > 0)
  batchClosing.value = ok
  return ok ? { live, ended } : null
}

async function sendBatchClose(targets, ended) {
  let res
  try {
    res = await api.post('/sessions/batch-close', { trace_ids: targets.map(s => s.trace_id) })
  } catch (e) {
    res = { ok: false, msg: e?.message }
  }
  if (res.ok === false) {
    flash(t('sessions.sessions_view.batch_close_failed', { msg: res.msg || res.error || t('sessions.sessions_view.unknown_error') }), 'error')
    return
  }
  clearSelection()
  const closed = res.closed?.length ?? targets.length
  const already = ended + (res.skipped?.length || 0)
  flash(already
    ? t('sessions.sessions_view.batch_closed_already', { n: closed, already }, closed)
    : t('sessions.sessions_view.batch_closed', { n: closed }, closed))
  await reload()
}

async function batchClose() {
  const targets = closableSelected.value
  if (!targets.length) return
  batchClosing.value = true
  try {
    const plan = await confirmBatchClose(targets)
    if (!plan) return
    await stopFirst(plan.live)
    await sendBatchClose(targets, plan.ended)
  } finally {
    batchClosing.value = false
  }
}

// Add/remove a custom tag on one row: call the API, patch that row's chips
// from the returned slugs, and refresh the facet's custom-tag options so a
// brand-new tag appears (or a now-unused one drops off).
async function onTagChange(traceId, slug, op) {
  const { tags, error } = await (op === 'add' ? addTag : removeTag)(traceId, slug)
  if (error) { flash(error, 'error'); return }
  patchRowTags(sessions, traceId, tags)
  loadCustomTags()
}

async function loadRepoOptions() {
  try {
    const res = await api.get('/repos')
    repoOptions.value = (res.repos || []).map(r => r.name)
    // Drop a stale saved filter if that repo is no longer registered.
    if (repoFilter.value !== 'all' && !repoOptions.value.includes(repoFilter.value)) {
      repoFilter.value = 'all'
    }
  } catch {
    repoOptions.value = []
  }
}

query.persistAndReload(reload)

const publishHeader = useTraceHeaderPublisher()
watch([activeCount, totalCount, refreshing, activeStatusesOn], () => {
  publishHeader({
    activeCount: activeCount.value,
    tabCount: totalCount.value,
    refreshing: refreshing.value,
    onRefresh: refresh,
    activePillOn: activeStatusesOn.value,
    onActivePill: query.toggleActiveStatuses,
  })
}, { immediate: true })

onMounted(() => {
  window.addEventListener('keydown', onEscape)
  loadRepoOptions()
  loadCustomTags()
  reload()
})

onBeforeUnmount(() => window.removeEventListener('keydown', onEscape))
</script>

<template>
  <div
    class="sticky-page-root"
    :style="{ '--regin-trace-header-h': stickyHeaderHeight ? stickyHeaderHeight + 'px' : '0px' }"
  >
    <!-- The toolbar pins to the top of `.content-scroll` so search / grouping
         state stays visible while scrolling a long session list. -->
    <div
      ref="stickyHeaderEl"
      class="sticky -top-4 lg:-top-6 z-20 bg-white -mx-4 -mt-4 px-4 pt-4 lg:-mx-8 lg:-mt-6 lg:px-8 lg:pt-6 pb-3 mb-4 border-b border-slate-200 shadow-[0_2px_4px_-2px_rgba(15,23,42,0.06)]"
    >
      <SessionToolbar
        v-model:search="searchInput"
        v-model:scope="searchScope"
        v-model:group="groupMode"
        v-model:range="range"
        v-model:kind="kind"
        v-model:status="statusFilter"
        v-model:tag="tagFilter"
        v-model:repo="repoFilter"
        v-model:feature="featureFilter"
        v-model:trace-id="traceIdInput"
        :scope-options="SCOPE_OPTIONS"
        :range-options="RANGE_OPTIONS"
        :range-label="rangeLabel"
        :range-narrowed="rangeNarrowed"
        :range-start="customStart"
        :range-end="customEnd"
        :kind-options="KIND_OPTIONS"
        :status-options="statusOptions"
        :tag-options="tagOptions"
        :repo-options="repoOptions"
        :repo-counts="repoCounts"
        :feature-current="featureRow"
        :filter-count="filterCount"
        :selection-count="selectionCount"
        :batch-deleting="batchDeleting"
        :batch-closing="batchClosing"
        :closable-count="closableSelected.length"
        @search="runSearch"
        @reset="query.resetFilters(reload)"
        @feature-picked="query.pickedFeature"
        @batch-delete="batchDelete"
        @batch-close="batchClose"
        @clear-selection="clearSelection"
        @range-preset="(v) => query.selectRangePreset(v)"
        @range-pick="(d) => query.pickRangeDay(d)"
        @range-clear="query.clearFilter('range')"
      >
        <template #actions>
          <NewSessionButton scope="sessions-list" @launched="onLaunched" />
        </template>
      </SessionToolbar>

      <SessionActiveFilters
        :filters="activeFilters"
        @clear="(key) => query.clearFilter(key)"
        @clear-all="query.resetFilters(reload)"
      />

      <Button
        v-if="hiddenRunCount || runsShown"
        variant="link"
        size="sm"
        class="mt-1"
        :title="runsShown ? t('sessions.sessions_view.runs_fold_title') : t('sessions.sessions_view.runs_list_title')"
        @click="query.toggleRuns(reload)"
      >{{ runsShown ? t('sessions.sessions_view.hide_runs') : runsHiddenLabel }}</Button>

      <Button
        v-if="hiddenEmptyCount || emptyShown"
        variant="link"
        size="sm"
        class="mt-1"
        :title="emptyShown ? t('sessions.sessions_view.empty_fold_title') : t('sessions.sessions_view.empty_why_title')"
        @click="query.toggleEmpty(reload)"
      >{{ emptyShown ? t('sessions.sessions_view.hide_empty') : emptyHiddenLabel }}</Button>
    </div>

    <div class="slist">
      <div v-if="loading && !sessions.length" class="empty-state">{{ t('sessions.sessions_view.loading') }}</div>

      <div v-if="sessions.length" class="slist__grid">
        <div class="slist__head">
          <div class="slist__head-check">
            <Checkbox
              :model-value="allSelected"
              :indeterminate="selectionCount > 0 && !allSelected"
              :title="selectAllTitle"
              :aria-label="t('sessions.sessions_view.select_all_aria')"
              @update:model-value="toggleSelectAll"
            />
          </div>
          <div></div>
          <div>{{ t('sessions.sessions_view.col.session') }}</div>
          <div>{{ t('sessions.sessions_view.col.repo') }}</div>
          <div :title="t('sessions.sessions_view.col.activity_title')">{{ t('sessions.sessions_view.col.activity') }}</div>
          <div>{{ t('sessions.sessions_view.col.context') }}</div>
          <div :title="t('sessions.sessions_view.col.elapsed_title')">{{ t('sessions.sessions_view.col.elapsed') }}</div>
          <div>{{ t('sessions.sessions_view.col.last_seen') }}</div>
        </div>

        <template v-for="group in groups" :key="group.key">
          <div v-if="group.label" class="slist__group" :class="`slist__group--${group.tone}`">
            <span class="slist__group-label">
              <span v-if="group.tone === 'live'" class="slist__group-dot" aria-hidden="true"></span>
              {{ group.label }}
            </span>
            <span class="slist__group-count">{{ groupCount(group) }}</span>
          </div>
          <SessionListRow
            v-for="s in group.rows"
            :key="s.trace_id"
            :s="s"
            :clock="serverClock"
            :selected="selectedIds.has(s.trace_id)"
            :is-deleting="deleting === s.trace_id"
            :is-closing="closing === s.trace_id"
            @toggle="(checked, shift) => toggleOne(s.trace_id, checked, shift)"
            @delete="deleteSession"
            @close="closeSession"
            @add-tag="(slug) => onTagChange(s.trace_id, slug, 'add')"
            @remove-tag="(slug) => onTagChange(s.trace_id, slug, 'remove')"
          />
        </template>
      </div>

      <ul v-if="sessions.length" class="slist__cards">
        <template v-for="group in groups" :key="group.key">
          <li v-if="group.label" class="slist__group slist__group--card" :class="`slist__group--${group.tone}`">
            <span class="slist__group-label">{{ group.label }}</span>
            <span class="slist__group-count">{{ groupCount(group) }}</span>
          </li>
          <SessionCard
            v-for="s in group.rows"
            :key="s.trace_id"
            :s="s"
            :clock="serverClock"
            :selected="selectedIds.has(s.trace_id)"
            :is-deleting="deleting === s.trace_id"
            :is-closing="closing === s.trace_id"
            @toggle="(checked, shift) => toggleOne(s.trace_id, checked, shift)"
            @delete="deleteSession"
            @close="closeSession"
            @add-tag="(slug) => onTagChange(s.trace_id, slug, 'add')"
            @remove-tag="(slug) => onTagChange(s.trace_id, slug, 'remove')"
          />
        </template>
      </ul>

      <i18n-t
        v-if="!sessions.length && !loading && activeSearch"
        keypath="sessions.sessions_view.no_match"
        tag="p"
        class="empty-state"
        scope="global"
      >
        <template #scope>{{ t(`sessions.sessions_view.scope_word.${searchScope}`) }}</template>
        <template #query><code class="cell-code">{{ activeSearch }}</code></template>
      </i18n-t>
      <p v-else-if="!sessions.length && !loading" class="empty-state">
        {{ t('sessions.sessions_view.empty') }}
      </p>

      <CursorControls
        v-if="sessions.length"
        :count="sessions.length"
        :total="totalCount"
        :has-next="hasNext"
        :loading-more="loadingMore"
        :label="t('sessions.sessions_view.cursor_label')"
        :note="footerNote"
        @load-more="loadMore"
      />
    </div>
  </div>
</template>

<style scoped>
.slist {
  background: var(--color-surface);
  border: 1px solid var(--color-border-subtle);
  border-radius: 0.875rem;
  margin-bottom: 1rem;
  overflow: hidden;
}

/* One grid template, declared once and consumed by the column header and
 * every row — the row lives in its own SFC, so a shared custom property is
 * what keeps the two in lockstep. */
.slist__grid { --session-cols: 26px 36px minmax(220px, 1fr) 104px 138px 132px 152px 84px; }
.slist__grid { display: none; padding: 0.25rem 0 0.375rem; }

.slist__head {
  align-items: center;
  border-bottom: 1px solid var(--color-border-subtle);
  color: var(--color-fg-faint);
  column-gap: 0.75rem;
  display: grid;
  font-size: 0.625rem;
  font-weight: 700;
  grid-template-columns: var(--session-cols);
  letter-spacing: 0.1em;
  padding: 0.5rem 0.875rem;
  text-transform: uppercase;
}
.slist__head-check { display: flex; }

.slist__group {
  align-items: center;
  display: flex;
  gap: 0.625rem;
  padding: 0.875rem 0.875rem 0.375rem;
}
.slist__group::after {
  background: var(--color-border-subtle);
  content: '';
  flex: 1 1 auto;
  height: 1px;
}
.slist__group-label {
  align-items: center;
  display: inline-flex;
  flex: 0 0 auto;
  font-size: 0.59375rem;
  font-weight: 700;
  gap: 0.4375rem;
  letter-spacing: 0.12em;
  text-transform: uppercase;
}
.slist__group--live .slist__group-label { color: var(--color-emerald-700); }
.slist__group--muted .slist__group-label { color: var(--color-fg-faint); }
.slist__group-dot {
  background: var(--color-emerald-500);
  border-radius: 9999px;
  height: 0.375rem;
  width: 0.375rem;
}
.slist__group-count {
  color: var(--color-fg-faint);
  flex: 0 0 auto;
  font-size: 0.6875rem;
  font-variant-numeric: tabular-nums;
  order: 3;
}

.slist__cards { display: flex; flex-direction: column; }

@media (min-width: 640px) {
  .slist__grid { display: block; }
  .slist__cards { display: none; }
}
</style>

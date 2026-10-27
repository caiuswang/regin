<script setup>
import { computed, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import Badge from '../Badge.vue'
import Card from '../Card.vue'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import { AGO_DATED, fmtAgo } from '../../utils/time.js'

const props = defineProps({
  repo: { type: String, required: true },
  data: { type: Object, default: null },
  busy: { type: Boolean, default: false },
})

const emit = defineEmits(['refresh', 'error'])

const route = useRoute()
const router = useRouter()
const { confirm } = useConfirm()
const i18n = useI18n()
const { t } = i18n

const SEARCH_KEY = 'regin_proposal_runs_search'
const STATE_KEY = 'regin_proposal_runs_state'
const REVIEW_KEY = 'regin_proposal_runs_review'
const DRIFT_KEY = 'regin_proposal_runs_drift'
const SORT_KEY = 'regin_proposal_runs_sort'

const STATE_VALUES = ['all', 'queued', 'running', 'waiting_for_permission', 'completed', 'failed', 'timed_out', 'cancelled']
const REVIEW_VALUES = ['all', 'pending_review', 'changes_requested', 'ready_to_apply', 'partially_applied', 'applied']
const DRIFT_VALUES = ['all', 'drifted', 'clean']
const SORT_VALUES = ['newest', 'oldest', 'revisions', 'drafts']

const STATE_OPTIONS = computed(() => STATE_VALUES.map((value) => ({ value, label: t(`guidance.proposal_runs_list.state_option.${value}`) })))
const REVIEW_OPTIONS = computed(() => REVIEW_VALUES.map((value) => ({ value, label: t(`guidance.proposal_runs_list.review_option.${value}`) })))
const DRIFT_OPTIONS = computed(() => DRIFT_VALUES.map((value) => ({ value, label: t(`guidance.proposal_runs_list.drift_option.${value}`) })))
const SORT_OPTIONS = computed(() => SORT_VALUES.map((value) => ({ value, label: t(`guidance.proposal_runs_list.sort_option.${value}`) })))

const PAGE_SIZE = 25

const search = ref(localStorage.getItem(SEARCH_KEY) || '')
const stateFilter = ref(localStorage.getItem(STATE_KEY) || 'all')
const reviewFilter = ref(localStorage.getItem(REVIEW_KEY) || 'all')
const driftFilter = ref(localStorage.getItem(DRIFT_KEY) || 'all')
const sort = ref(localStorage.getItem(SORT_KEY) || 'newest')
const page = ref(1)

watch(search, (v) => { localStorage.setItem(SEARCH_KEY, v); page.value = 1 })
watch(stateFilter, (v) => { localStorage.setItem(STATE_KEY, v); page.value = 1 })
watch(reviewFilter, (v) => { localStorage.setItem(REVIEW_KEY, v); page.value = 1 })
watch(driftFilter, (v) => { localStorage.setItem(DRIFT_KEY, v); page.value = 1 })
watch(sort, (v) => { localStorage.setItem(SORT_KEY, v) })

const allRuns = computed(() => props.data?.runs || [])

function matchesDrift(run) {
  const hasDrift = (run.open_drift_note_count || 0) > 0
  if (driftFilter.value === 'drifted') return hasDrift
  if (driftFilter.value === 'clean') return !hasDrift
  return true
}

const filtered = computed(() => {
  const q = search.value.trim().toLowerCase()
  const rows = allRuns.value.filter((run) => {
    const state = run.state || 'completed'
    if (stateFilter.value !== 'all' && state !== stateFilter.value) return false
    if (reviewFilter.value !== 'all') {
      const rs = run.review_state || 'pending_review'
      if (rs !== reviewFilter.value) return false
    }
    if (!matchesDrift(run)) return false
    if (q) {
      const blob = `${run.id} ${run.title || ''} ${run.topic_request || ''} ${run.provider || ''} ${run.review_state || ''} ${state} ${run.agent || ''}`.toLowerCase()
      if (!blob.includes(q)) return false
    }
    return true
  })
  const cmp = ({
    newest: (a, b) => activityTs(b) - activityTs(a),
    oldest: (a, b) => activityTs(a) - activityTs(b),
    revisions: (a, b) => (b.revision_count || 0) - (a.revision_count || 0),
    drafts: (a, b) => (b.draft_topic_count || 0) - (a.draft_topic_count || 0),
  })[sort.value] || (() => 0)
  return rows.slice().sort(cmp)
})

const totalPages = computed(() => Math.max(1, Math.ceil(filtered.value.length / PAGE_SIZE)))
const pagedRuns = computed(() => {
  const start = (page.value - 1) * PAGE_SIZE
  return filtered.value.slice(start, start + PAGE_SIZE)
})

watch(totalPages, (n) => {
  if (page.value > n) page.value = n
})

const hasActiveFilter = computed(() =>
  search.value || stateFilter.value !== 'all' || reviewFilter.value !== 'all'
    || driftFilter.value !== 'all' || sort.value !== 'newest'
)

function clearFilters() {
  search.value = ''
  stateFilter.value = 'all'
  reviewFilter.value = 'all'
  driftFilter.value = 'all'
  sort.value = 'newest'
}

function withQuery(next) {
  return { ...route.query, ...next }
}

function chooseRun(id) {
  router.replace({
    query: withQuery({ tab: 'proposals', proposal: id, revision: undefined, draft: undefined }),
  })
}

async function onDelete(run) {
  const ok = await confirm(t('guidance.proposal_runs_list.confirm_delete_title'), t('guidance.proposal_runs_list.confirm_delete_body', { id: run.id }), true)
  if (!ok) return
  try {
    const result = await api.post(`/repos/${props.repo}/topics/proposals/${run.id}/delete`, {})
    if (!result.ok) {
      emit('error', result.msg || result.error || t('guidance.proposal_runs_list.err_delete_failed'))
      return
    }
    emit('refresh')
  } catch (err) {
    emit('error', err.message || String(err))
  }
}

function proposalStateColor(state) {
  if (state === 'completed') return 'green'
  if (state === 'failed' || state === 'timed_out') return 'red'
  if (state === 'waiting_for_permission') return 'yellow'
  if (state === 'running' || state === 'queued') return 'blue'
  if (state === 'cancelled') return 'gray'
  return 'gray'
}

function proposalReviewColor(status) {
  if (status === 'ready_to_apply') return 'green'
  if (status === 'applied') return 'green'
  if (status === 'changes_requested') return 'yellow'
  if (status === 'partially_applied') return 'blue'
  return 'gray'
}

// Sort key: last content change (generate / regenerate / downgrade /
// restore), not the creation-time run id — a regenerated run should sort
// as fresh even though its id is old.
function activityTs(run) {
  const t = Date.parse(run.last_activity_at || '')
  return Number.isNaN(t) ? 0 : t
}
</script>

<template>
  <Card :no-padding="true">
    <div class="topics-panel-header">
      <div>
        <h2>{{ t('guidance.proposal_runs_list.title') }}</h2>
        <p class="topics-panel-caption">{{ t('guidance.proposal_runs_list.caption') }}</p>
      </div>
      <Badge color="purple" :label="`${filtered.length} / ${allRuns.length}`" />
    </div>
    <div class="topics-runs-filterbar">
      <input
        v-model="search"
        type="search"
        class="topics-input topics-input-grow focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
        :placeholder="t('guidance.proposal_runs_list.search_placeholder')"
        :aria-label="t('guidance.proposal_runs_list.search_aria')"
      >
      <span class="inline-block w-40">
        <Select v-model="stateFilter" :options="STATE_OPTIONS" block :aria-label="t('guidance.proposal_runs_list.filter_state_aria')" />
      </span>
      <span class="inline-block w-40">
        <Select v-model="reviewFilter" :options="REVIEW_OPTIONS" block :aria-label="t('guidance.proposal_runs_list.filter_review_aria')" />
      </span>
      <span class="inline-block w-40">
        <Select v-model="driftFilter" :options="DRIFT_OPTIONS" block :aria-label="t('guidance.proposal_runs_list.filter_drift_aria')" />
      </span>
      <span class="inline-block w-40">
        <Select v-model="sort" :options="SORT_OPTIONS" block :aria-label="t('guidance.proposal_runs_list.sort_aria')" />
      </span>
      <Button
        v-if="hasActiveFilter"
        variant="secondary"
        size="sm"
        @click="clearFilters"
      >{{ t('common.actions.clear') }}</Button>
    </div>
    <!-- Below md the 7-column table forces per-row horizontal panning, so the
         runs render as stacked card rows instead; the table stays for ≥md. -->
    <div class="md:hidden">
      <div v-for="run in pagedRuns" :key="`card-${run.id}`" class="border-b border-border last:border-b-0">
        <Button
          variant="ghost"
          class="h-auto w-full flex-col items-start gap-1.5 whitespace-normal rounded-none px-4 py-3 text-left font-normal"
          @click="chooseRun(run.id)"
        >
          <span class="text-sm font-medium text-fg line-clamp-2">{{ run.title || t('guidance.proposal_runs_list.untitled') }}</span>
          <span class="flex flex-wrap items-center gap-1.5">
            <Badge :color="proposalStateColor(run.state)" :label="enumLabel(i18n, 'proposal_state', run.state || 'completed')" />
            <Badge :color="proposalReviewColor(run.review_state)" :label="(run.review_state || 'pending_review').replaceAll('_', ' ')" />
            <Badge v-if="run.open_drift_note_count" color="yellow" :label="t('guidance.proposal_runs_list.wiki_drift_badge', { n: run.open_drift_note_count })" />
          </span>
          <span class="text-xs text-fg-muted">{{ run.provider }}<template v-if="run.agent"> · {{ run.agent }}</template><template v-if="fmtAgo(run.last_activity_at, AGO_DATED)"> {{ t('guidance.proposal_runs_list.updated', { ago: fmtAgo(run.last_activity_at, AGO_DATED) }) }}</template></span>
          <span v-if="run.error" class="text-xs text-danger line-clamp-2">{{ run.error }}</span>
        </Button>
        <div class="flex justify-end px-4 pb-2">
          <Button variant="danger" size="sm" :disabled="busy" @click="onDelete(run)">{{ t('common.actions.delete') }}</Button>
        </div>
      </div>
      <p v-if="!allRuns.length" class="px-4 py-6 text-sm text-fg-faint">{{ t('guidance.proposal_runs_list.empty') }}</p>
      <p v-else-if="!pagedRuns.length" class="px-4 py-6 text-sm text-fg-faint">
        {{ t('guidance.proposal_runs_list.no_match') }}
        <Button variant="link" class="ml-1 min-h-9" @click="clearFilters">{{ t('common.list_toolbar.clear_filters') }}</Button>
      </p>
    </div>
    <div class="hidden md:block overflow-x-auto">
    <table class="tbl tbl-workbench">
      <thead>
        <tr>
          <th>{{ t('guidance.proposal_runs_list.col_run') }}</th>
          <th>{{ t('guidance.proposal_runs_list.col_state') }}</th>
          <th>{{ t('guidance.proposal_runs_list.col_provider') }}</th>
          <th>{{ t('guidance.proposal_runs_list.col_review') }}</th>
          <th class="text-right">{{ t('guidance.proposal_runs_list.col_revisions') }}</th>
          <th class="text-right">{{ t('guidance.proposal_runs_list.col_drafts') }}</th>
          <th class="text-right">{{ t('guidance.proposal_runs_list.col_reviewed') }}</th>
          <th class="text-right"></th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="run in pagedRuns"
          :key="run.id"
          class="topics-row-selectable cursor-pointer"
          @click="chooseRun(run.id)"
        >
          <td>
            <Button
              variant="ghost"
              class="topics-row-button h-auto whitespace-normal rounded-none font-normal"
              @click.stop="chooseRun(run.id)"
            >
              <div class="topics-row-title line-clamp-2" :title="run.topic_request || run.title || ''">{{ run.title || t('guidance.proposal_runs_list.untitled') }}</div>
              <div class="topics-row-meta text-slate-500">
                <code class="text-[11px]">{{ run.id }}</code>
                <span v-if="fmtAgo(run.last_activity_at, AGO_DATED)" class="ml-1 text-[11px]">{{ t('guidance.proposal_runs_list.updated', { ago: fmtAgo(run.last_activity_at, AGO_DATED) }) }}</span>
              </div>
              <div v-if="run.open_drift_note_count" class="topics-row-meta mt-0.5">
                <Badge
                  color="yellow"
                  :label="t('guidance.proposal_runs_list.wiki_drift_badge', { n: run.open_drift_note_count })"
                  :title="t('guidance.proposal_runs_list.drift_title', { topics: (run.open_drift_topics || []).join(', ') })"
                />
              </div>
              <div v-if="run.error" class="topics-row-meta text-red-600 line-clamp-2">{{ run.error }}</div>
            </Button>
          </td>
          <td><Badge :color="proposalStateColor(run.state)" :label="enumLabel(i18n, 'proposal_state', run.state || 'completed')" /></td>
          <td>{{ run.provider }}<span v-if="run.agent" class="text-xs text-slate-500"> · {{ run.agent }}</span></td>
          <td><Badge :color="proposalReviewColor(run.review_state)" :label="(run.review_state || 'pending_review').replaceAll('_', ' ')" /></td>
          <td class="text-right">{{ run.revision_count || (run.latest_revision_number ? 1 : 0) }}</td>
          <td class="text-right">{{ run.draft_topic_count }}</td>
          <td class="text-right">{{ run.reviewed_count }}</td>
          <td class="text-right">
            <Button
              variant="danger"
              size="sm"
              :disabled="busy"
              @click.stop="onDelete(run)"
            >{{ t('common.actions.delete') }}</Button>
          </td>
        </tr>
        <tr v-if="!allRuns.length">
          <td colspan="8" class="text-gray-500">{{ t('guidance.proposal_runs_list.empty') }}</td>
        </tr>
        <tr v-else-if="!pagedRuns.length">
          <td colspan="8" class="text-gray-500">
            {{ t('guidance.proposal_runs_list.no_match') }}
            <Button variant="link" class="ml-2" @click="clearFilters">{{ t('common.list_toolbar.clear_filters') }}</Button>
          </td>
        </tr>
      </tbody>
    </table>
    </div>
    <div v-if="totalPages > 1" class="topics-runs-pagination">
      <Button variant="secondary" size="sm" :disabled="page <= 1" @click="page--">{{ t('guidance.proposal_runs_list.prev') }}</Button>
      <span class="text-xs text-slate-600">{{ t('guidance.proposal_runs_list.pagination', { page, total: totalPages, count: filtered.length }, filtered.length) }}</span>
      <Button variant="secondary" size="sm" :disabled="page >= totalPages" @click="page++">{{ t('guidance.proposal_runs_list.next') }}</Button>
    </div>
  </Card>
</template>

<script setup>
// Every defect, findable after it has left the triage queue (D2).
//
// A child of the Pipeline shell, not a tab: defects are routed from the
// Features rail, and this page is where a closed, declined or snoozed one is
// found again. Every narrowing is in the URL and the server applies all of
// it — `GET /api/defects` is an offset page with its own counts, so nothing
// here filters or counts a loaded array.
import { computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import api from '../api'
import { usePipelineHeaderPublisher } from '../composables/usePipelineHeader'
import { scopeParam } from '../composables/usePipelineScope'
import { usePage } from '../composables/usePage'
import { listStatusState, useListQuery } from '../composables/useListQuery'
import { useFlash } from '../composables/useFlash'
import { invalidatePipelineCounts } from '../composables/usePipelineCounts'
import { usePipelineLive } from '../composables/usePipelineEvents'
import { usePipelineCreate } from '../composables/usePipelineCreate'
import { useTaskShortcuts } from '../composables/useTaskShortcuts'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import ListStatus from '../components/ListStatus.vue'
import PageControls from '../components/PageControls.vue'
import PipelineListToolbar from '../components/PipelineListToolbar.vue'
import DefectRow from '../components/defects/DefectRow.vue'
import PipelineCreateButton from '../components/pipeline/PipelineCreateButton.vue'
import PlSlot from '../components/pipeline/PlSlot.vue'
import { useRefResolve } from '../composables/useRefResolve.js'

const route = useRoute()
const router = useRouter()
const publish = usePipelineHeaderPublisher()
const { flash } = useFlash()
const { t } = useI18n()

// `lib/defects/query.py::SORTS`, restated so the select is never empty.
const SORT_KEYS = ['opened', 'updated', 'round', 'status', 'feature']
const sortOptions = computed(() => SORT_KEYS.map(value => ({
  value, label: t(`pipeline.defects_view.sort.${value}`),
})))

const list = useListQuery({
  defaults: { q: '', status: '', triage: '', sort: 'opened:desc' },
  facets: ['status', 'triage'],
  kept: ['feature_id', 'queue'],
})
const { state } = list

const {
  items, loading, error, loaded, population, applied,
  page, pageSize, total, pageCount, hasNext, hasPrev, load,
} = usePage({
  path: '/defects',
  buildQuery: () => ({
    q: state.value.q,
    status: state.value.status,
    triage: state.value.triage,
    sort: state.value.sort,
    feature_id: route.query.feature_id,
    queue: route.query.queue,
    project: scopeParam(route.query.project),
    with_fix_state: '1',
  }),
})

const facets = computed(() => [
  { key: 'status', label: t('pipeline.defects_view.facet.status'), value: state.value.status, options: [
    { value: '', label: t('pipeline.defects_view.facet.any_status') },
    { value: 'open', label: t('pipeline.defects_view.facet.open') },
    { value: 'closed', label: t('pipeline.defects_view.facet.closed') },
  ] },
  { key: 'triage', label: t('pipeline.defects_view.facet.triage'), value: state.value.triage, options: [
    { value: '', label: t('pipeline.defects_view.facet.any_triage') },
    { value: 'queue', label: t('pipeline.defects_view.facet.queue') },
    { value: 'snoozed', label: t('pipeline.defects_view.facet.snoozed') },
    { value: 'declined', label: t('pipeline.defects_view.facet.declined') },
  ] },
])

// One resolve for the page's fix tasks, not one per row.
const { items: fixItems } = useRefResolve(() => items.value
  .filter(d => d.fix_task_id).map(d => `task:${d.fix_task_id}`))

const appliedSort = computed(() => applied.value?.sort || state.value.sort)
const sortKey = computed(() => appliedSort.value.split(':')[0])
const sortDir = computed(() => (appliedSort.value.split(':')[1] === 'asc' ? 'asc' : 'desc'))
const canWrite = computed(() => api.getStoredUser()?.role !== 'viewer')
const featureId = computed(() => route.query.feature_id || '')
const queueOut = computed(() => route.query.queue === 'out')
const featuresTo = computed(() => ({ path: '/features', query: route.query.project ? { project: route.query.project } : {} }))
const status = computed(() => listStatusState({
  loaded: loaded.value, error: error.value, items: items.value,
  total: total.value, population: population.value,
}))

watch(() => t('pipeline.defects_view.subline'), subline => publish({ subline }), { immediate: true })

const { openCreate } = usePipelineCreate()
useTaskShortcuts({ c: () => { if (canWrite.value) openCreate('defect') } })

function gotoPage(index) {
  list.patch({ page: String(Math.max(0, Math.min(pageCount.value - 1, index))) })
}

function clearKept(key) {
  const query = { ...route.query }
  delete query[key]
  delete query.page
  router.replace({ path: route.path, query })
}

async function reload() {
  page.value = state.value.page
  pageSize.value = state.value.size
  await load()
}
usePipelineLive(reload)
watch(() => (route.path === '/defects' ? JSON.stringify(route.query) : null),
  (key) => { if (key != null) reload() }, { immediate: true })

// A merge deletes the row it was made on; the keeper is the one to show.
function onChanged(message, info) {
  if (message) {
    flash(message, 'success', info?.keeper
      ? { link: { to: `/defects/${info.keeper}`, label: t('pipeline.defect_remedy.open', { id: info.keeper }) } } : {})
  }
  invalidatePipelineCounts()
  if (info?.keeper) {
    router.push(`/defects/${info.keeper}`)
    return
  }
  load()
}
</script>

<template>
  <div class="dv" data-testid="defects-list-page" data-pl-part="sheet">
    <Teleport v-if="canWrite" defer to="#pipeline-actions">
      <PipelineCreateButton kind="defect" testid="defect-new" />
    </Teleport>

    <PlSlot name="DefectsHead" :total="loaded && !error ? total : null" :back-to="featuresTo" />

    <PipelineListToolbar
      :q="state.q"
:search-label="t('pipeline.defects_view.search_label')"
      :search-placeholder="t('pipeline.defects_view.search_placeholder')"
      :facets="facets"
      :sort-options="sortOptions"
      :sort-key="sortKey"
      :sort-dir="sortDir"
      :total="loaded ? total : null"
      :population="population"
      noun="defect"
      :dirty-count="list.dirtyCount.value"
      @patch="list.patch"
      @reset="list.reset"
    >
      <template #controls>
        <span v-if="featureId" class="dv-chip" data-testid="defects-feature-chip" data-pl-part="tag">
          <router-link :to="`/features/${featureId}`">{{ t('pipeline.defects_view.feature_chip', { id: featureId }) }}</router-link>
          <Button variant="ghost" size="icon" class="dv-chip__x"
                  :aria-label="t('pipeline.defects_view.feature_clear_aria', { id: featureId })"
                  data-testid="defects-feature-clear" @click="clearKept('feature_id')"
          ><Icon name="x" :size="12" /></Button>
        </span>
        <span v-if="queueOut" class="dv-chip" data-testid="defects-queue-chip" data-pl-part="tag">
          {{ t('pipeline.defects_view.queue_chip') }}
          <Button variant="ghost" size="icon" class="dv-chip__x"
                  :aria-label="t('pipeline.defects_view.queue_clear_aria')"
                  data-testid="defects-queue-clear" @click="clearKept('queue')"
          ><Icon name="x" :size="12" /></Button>
        </span>
      </template>
    </PipelineListToolbar>

    <ListStatus
      :state="status"
      noun="defect"
      :total="total"
      :page="page"
      :dirty-count="list.dirtyCount.value"
      :error="error || ''"
      :empty-text="t('pipeline.defects_view.empty')"
      @retry="load"
      @clear="list.reset"
      @first-page="list.patch({ page: '0' })"
    />

    <ul v-if="status === 'rows'" class="dv-list ledger-grid" :class="{ 'is-busy': loading }" data-testid="defects-list">
      <DefectRow
        v-for="d in items"
        :key="d.id"
        :defect="d"
        :can-write="canWrite"
        :fix-items="fixItems"
        collapsible
        @changed="onChanged"
      />
    </ul>

    <PageControls
      v-if="loaded && total > pageSize"
      :page="page"
      :page-count="pageCount"
      :total="total"
      :size="pageSize"
      :has-next="hasNext"
      :has-prev="hasPrev"
      :loading="loading"
      @prev="gotoPage(page - 1)"
      @next="gotoPage(page + 1)"
      @goto="gotoPage"
      @set-size="n => list.patch({ size: String(n) })"
    />
  </div>
</template>

<style scoped>
.dv { display: flex; flex-direction: column; gap: 0.75rem; min-width: 0; }
.dv-list { display: flex; flex-direction: column; gap: 0.5rem; }
.dv-list.is-busy { opacity: 0.6; }
.dv-chip {
    display: inline-flex; align-items: center; gap: 0.2rem;
    border: 1px solid var(--color-border); border-radius: 999px;
    padding: 0 0.15rem 0 0.6rem; font-size: 12px;
}
.dv-chip a { color: var(--color-primary); text-decoration: none; }
.dv-chip .dv-chip__x { width: 22px; height: 22px; }
</style>

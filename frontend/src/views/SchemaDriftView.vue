<script setup>
import { ref, computed, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import { useConfirm } from '../composables/useConfirm'
import { useDiagnosticsState } from '../composables/useDiagnosticsState'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import StatCard from '../components/StatCard.vue'
import ToggleSwitch from '../components/ToggleSwitch.vue'
import SchemaExpansionPanel from '../components/SchemaExpansionPanel.vue'
import Button from '../components/ui/Button.vue'
import Input from '../components/ui/Input.vue'
import Tabs from '../components/ui/Tabs.vue'

const { t } = useI18n()
const { confirm } = useConfirm()
const { enabled: diagEnabled, setEnabled: setDiag } = useDiagnosticsState()

async function toggleDiagnostics() {
  try { await setDiag(!diagEnabled.value) }
  catch (e) { error.value = e.message || String(e) }
}

const schemas = ref([])
const allAgents = ref([])
let didInit = false                     // first load picks a default agent tab
const driftsBySchema = ref({})          // `${agent}::${tool}` -> drift rows
const schemaBySchema = ref({})          // `${agent}::${tool}` -> merged schema doc
const diffBySchema = ref({})            // `${agent}::${tool}` -> {current, proposed, unified_diff}
const tabBySchema = ref({})             // `${agent}::${tool}` -> 'schema' | 'diff' | 'findings'
const detailById = ref({})              // drift_id -> detail payload
const detailLoading = ref({})           // drift_id -> bool
const expandedSchema = ref(null)        // `${agent}::${tool}`
const expandedDrift = ref(null)         // drift_id

const search = ref('')
const stateFilter = ref('all')
const agentFilter = ref('')
const loading = ref(false)
const error = ref('')

const STATE_COLOR = { clean: 'green', drift: 'yellow', overlaid: 'blue' }

function stateLabel(state) {
  return state in STATE_COLOR ? t(`misc.schema_drift_view.state.${state}`) : state
}

const stateChips = computed(() => ['all', 'drift', 'clean', 'overlaid'].map(value => ({
  value, label: t(`misc.schema_drift_view.state_chip.${value}`),
})))

// Tools vs hook events are separate subject_kind axes sharing the same
// table/UI. Default to tools so the page opens to its historical view.
const kindFilter = ref('tool')
const kindChips = computed(() => ['tool', 'hook_event'].map(value => ({
  value, label: t(`misc.schema_drift_view.kind.${value}`),
})))

// Rows scoped to the selected agent tab (empty tab value = "All agents").
// KPIs read off this so the strip reflects the active tab; the search/state
// chips narrow further in `filtered` without disturbing the counts.
const agentRows = computed(() =>
  agentFilter.value
    ? schemas.value.filter(s => s.agent === agentFilter.value)
    : schemas.value,
)

const kpi = computed(() => ({
  total: agentRows.value.length,
  clean: agentRows.value.filter(s => s.state === 'clean').length,
  drift: agentRows.value.filter(s => s.state === 'drift').length,
  overlaid: agentRows.value.filter(s => s.state === 'overlaid').length,
  pending_findings: agentRows.value.reduce((n, s) => n + (s.pending || 0), 0),
}))

const filtered = computed(() => {
  const term = search.value.trim().toLowerCase()
  return agentRows.value.filter(s => {
    if (stateFilter.value !== 'all' && s.state !== stateFilter.value) return false
    if (term && !s.tool.toLowerCase().includes(term)) return false
    return true
  })
})

// One pill per agent, plus an "All agents" tab when more than one exists.
const agentTabs = computed(() => {
  const tabs = allAgents.value.map(a => ({ value: a, label: a }))
  if (allAgents.value.length > 1) tabs.unshift({ value: '', label: t('misc.schema_drift_view.all_agents') })
  return tabs
})

// The Agent column is redundant once a single-agent tab is active.
const showAgentColumn = computed(() => !agentFilter.value && allAgents.value.length > 1)

function setAgent(a) {
  if (agentFilter.value === a) return
  agentFilter.value = a
  expandedSchema.value = null
  expandedDrift.value = null
}

// Key on subject_kind too: a tool and a hook event can share a name
// (e.g. nothing stops a future tool called `Stop`), so the kind must
// disambiguate the row's cached schema / drift / diff sub-docs.
function schemaKey(s) { return `${s.agent}::${s.subject_kind}::${s.tool}` }

async function loadSchemas() {
  loading.value = true
  error.value = ''
  try {
    // Always fetch the full multi-agent set: the agent tabs filter client
    // side, so a re-fetch per tab switch is unnecessary and would also
    // collapse `agents` to the single filtered agent server-side.
    const params = new URLSearchParams({ kind: kindFilter.value })
    const resp = await api.get(`/schema-drift/schemas?${params}`)
    schemas.value = resp.rows || []
    allAgents.value = resp.agents || []
    if (!didInit) {
      didInit = true
      // Open scoped to the first agent instead of a mixed multi-agent dump.
      if (allAgents.value.length) agentFilter.value = allAgents.value[0]
    } else if (agentFilter.value && !allAgents.value.includes(agentFilter.value)) {
      // The selected agent disappeared (its last finding was ratified away) —
      // fall back to the first remaining agent.
      agentFilter.value = allAgents.value[0] || ''
    }
  } catch (e) {
    error.value = e.message || String(e)
  } finally {
    loading.value = false
  }
}

function setKind(kind) {
  if (kindFilter.value === kind) return
  kindFilter.value = kind
  expandedSchema.value = null
  expandedDrift.value = null
  loadSchemas()
}

async function toggleSchema(s) {
  const key = schemaKey(s)
  if (expandedSchema.value === key) {
    expandedSchema.value = null
    expandedDrift.value = null
    return
  }
  expandedSchema.value = key
  expandedDrift.value = null
  // Default tab: Diff if there's drift to preview, otherwise Schema.
  const defaultTab = tabBySchema.value[key] || (s.pending > 0 ? 'diff' : 'schema')
  if (!tabBySchema.value[key]) {
    tabBySchema.value = { ...tabBySchema.value, [key]: defaultTab }
  }
  // Fetch schema body + drift list (and the diff, if that's the default
  // tab) in parallel. Without the diff prefetch here, opening a drifty
  // schema would land on the Diff tab but never trigger its fetch —
  // setTab is only wired to user clicks.
  const needsSchema = !schemaBySchema.value[key]
  const needsDrifts = !driftsBySchema.value[key]
  const needsDiff = defaultTab === 'diff' && !diffBySchema.value[key]
  try {
    const tasks = []
    if (needsSchema) {
      tasks.push(api.get(
        `/schema-drift/schema?${schemaQuery(s)}`,
      ).then(d => { schemaBySchema.value = { ...schemaBySchema.value, [key]: d } }))
    }
    if (needsDrifts) {
      tasks.push(api.get(
        `/schema-drift?agent=${encodeURIComponent(s.agent)}&status=pending&kind=${s.subject_kind}`,
      ).then(resp => {
        const forTool = (resp.rows || []).filter(
          r => r.tool_name === s.tool && r.subject_kind === s.subject_kind,
        )
        driftsBySchema.value = { ...driftsBySchema.value, [key]: forTool }
      }))
    }
    if (needsDiff) {
      tasks.push(api.get(
        `/schema-drift/schema/diff?${schemaQuery(s)}`,
      ).then(d => { diffBySchema.value = { ...diffBySchema.value, [key]: d } }))
    }
    await Promise.all(tasks)
  } catch (e) {
    error.value = e.message || String(e)
  }
}

// agent + tool + kind query shared by the schema and diff endpoints
// (both default kind to 'tool' server-side, so hook rows must pass it).
function schemaQuery(s) {
  return new URLSearchParams({
    agent: s.agent, tool: s.tool, kind: s.subject_kind,
  }).toString()
}

async function setTab(s, tab) {
  const key = schemaKey(s)
  tabBySchema.value = { ...tabBySchema.value, [key]: tab }
  if (tab === 'diff' && !diffBySchema.value[key]) {
    try {
      const d = await api.get(`/schema-drift/schema/diff?${schemaQuery(s)}`)
      diffBySchema.value = { ...diffBySchema.value, [key]: d }
    } catch (e) {
      error.value = e.message || String(e)
    }
  }
}

function activeTab(s) {
  return tabBySchema.value[schemaKey(s)] || 'schema'
}

async function toggleDrift(r) {
  if (expandedDrift.value === r.id) {
    expandedDrift.value = null
    return
  }
  expandedDrift.value = r.id
  if (detailById.value[r.id]) return
  detailLoading.value = { ...detailLoading.value, [r.id]: true }
  try {
    const d = await api.get(`/schema-drift/${r.id}/detail`)
    detailById.value = { ...detailById.value, [r.id]: d }
  } catch (e) {
    error.value = e.message || String(e)
  } finally {
    detailLoading.value = { ...detailLoading.value, [r.id]: false }
  }
}

async function ratify(r) {
  try {
    await api.post(`/schema-drift/${r.id}/ratify`, {})
    await refreshOpenSchema(r)
  } catch (e) { error.value = e.message || String(e) }
}

async function ignore(r) {
  try {
    await api.post(`/schema-drift/${r.id}/ignore`, {})
    await refreshOpenSchema(r)
  } catch (e) { error.value = e.message || String(e) }
}

async function discard(r) {
  const ok = await confirm(t('misc.schema_drift_view.discard_title'),
    t('misc.schema_drift_view.discard_body', { field: r.field_path }), true)
  if (!ok) return
  try {
    await api.delete(`/schema-drift/${r.id}`)
    await refreshOpenSchema(r)
  } catch (e) { error.value = e.message || String(e) }
}

async function refreshOpenSchema(r) {
  const key = `${r.agent}::${r.subject_kind}::${r.tool_name}`
  // Invalidate every cached sub-doc so re-expand re-fetches schema +
  // drift list + diff (ratify mutated the overlay).
  delete driftsBySchema.value[key]
  delete schemaBySchema.value[key]
  delete diffBySchema.value[key]
  await loadSchemas()
  expandedSchema.value = null
  const s = schemas.value.find(x => schemaKey(x) === key)
  if (s) await toggleSchema(s)
}

onMounted(loadSchemas)
</script>

<template>
  <div>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('misc.schema_drift_view.eyebrow') }}</div>
        <h1 class="page-title">{{ t('misc.schema_drift_view.title') }}</h1>
        <p class="page-subtitle">
          {{ t('misc.schema_drift_view.subtitle') }}
        </p>
      </div>
      <div class="page-actions">
        <ToggleSwitch
          :model-value="diagEnabled === true"
          @change="toggleDiagnostics"
          :on-label="t('misc.schema_drift_view.diag_on')"
          :off-label="t('misc.schema_drift_view.diag_off')"
        />
      </div>
    </header>

    <!-- === false: null means the state fetch hasn't answered yet, and the
         warning must not flash for installs where diagnostics is on. -->
    <div v-if="diagEnabled === false" class="banner banner-warn">
      <Badge color="yellow" :label="t('misc.schema_drift_view.off_badge')" />
      {{ t('misc.schema_drift_view.off_banner') }}
    </div>

    <Tabs
      class="kind-switch"
      :model-value="kindFilter"
      :tabs="kindChips"
      variant="segmented"
      :aria-label="t('misc.schema_drift_view.kind_aria')"
      @update:model-value="setKind"
    />

    <div
      v-if="agentTabs.length > 1"
      class="agent-tabs"
      role="tablist"
      :aria-label="t('misc.schema_drift_view.agent_aria')"
    >
      <Button
        v-for="tab in agentTabs" :key="tab.value || '__all__'"
        size="sm"
        class="text-xs"
        role="tab"
        :aria-selected="agentFilter === tab.value"
        :variant="agentFilter === tab.value ? 'primary' : 'secondary'"
        @click="setAgent(tab.value)"
      >{{ tab.label }}</Button>
    </div>

    <div class="kpi-grid">
      <StatCard>
        <div class="stat-label">{{ t('misc.schema_drift_view.kpi_schemas') }}</div>
        <div class="stat-value">{{ kpi.total }}</div>
      </StatCard>
      <StatCard>
        <div class="stat-label">{{ t('misc.schema_drift_view.kpi_clean') }}</div>
        <div class="stat-value">{{ kpi.clean }}</div>
      </StatCard>
      <StatCard>
        <div class="stat-label">{{ t('misc.schema_drift_view.kpi_drift') }}</div>
        <div class="stat-value">{{ kpi.drift }}</div>
      </StatCard>
      <StatCard>
        <div class="stat-label">{{ t('misc.schema_drift_view.kpi_overlaid') }}</div>
        <div class="stat-value">{{ kpi.overlaid }}</div>
      </StatCard>
      <StatCard>
        <div class="stat-label">{{ t('misc.schema_drift_view.kpi_pending') }}</div>
        <div class="stat-value stat-value--with-tag">
          {{ kpi.pending_findings }}
          <Badge v-if="kpi.pending_findings > 0" color="yellow" :label="t('misc.schema_drift_view.pending_badge')" />
        </div>
      </StatCard>
    </div>

    <div class="toolbar">
      <div class="toolbar-search">
        <Input
          type="search"
          class="focus-visible:outline-2 focus-visible:outline-blue-500"
          :placeholder="kindFilter === 'hook_event' ? t('misc.schema_drift_view.search_event') : t('misc.schema_drift_view.search_tool')"
          v-model="search"
        />
      </div>
      <span class="toolbar-count">{{ t('misc.schema_drift_view.schema_count', { n: filtered.length }, filtered.length) }}</span>
    </div>

    <div class="filter-row mb-4">
      <span class="filter-row-label">{{ t('misc.schema_drift_view.state_label') }}</span>
      <button
        v-for="c in stateChips" :key="c.value"
        type="button"
        class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ active: stateFilter === c.value }"
        @click="stateFilter = c.value"
      >{{ c.label }}</button>
    </div>

    <p v-if="error" class="banner banner-error">{{ error }}</p>

    <div v-if="loading" class="empty-state">{{ t('common.status.loading') }}</div>
    <div v-else-if="!filtered.length" class="empty-state">{{ t('misc.schema_drift_view.no_match') }}</div>

    <Card v-else :no-padding="true">
      <table class="tbl schemas-tbl">
        <thead>
          <tr>
            <th class="caret-col"></th>
            <th>{{ t('misc.schema_drift_view.col_schema') }}</th>
            <th v-if="showAgentColumn">{{ t('misc.schema_drift_view.col_agent') }}</th>
            <th>{{ t('misc.schema_drift_view.col_state') }}</th>
            <th class="text-right">{{ t('misc.schema_drift_view.col_pending') }}</th>
            <th class="text-right">{{ t('misc.schema_drift_view.col_ratified') }}</th>
            <th>{{ t('misc.schema_drift_view.col_overlay') }}</th>
            <th>{{ t('misc.schema_drift_view.col_last_drift') }}</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="s in filtered" :key="schemaKey(s)">
            <tr
              class="row-clickable focus-visible:outline-2 focus-visible:outline-blue-500"
              :class="{ 'tbl-row-active': expandedSchema === schemaKey(s) }"
              tabindex="0"
              @click="toggleSchema(s)"
              @keydown.enter.prevent="toggleSchema(s)"
              @keydown.space.prevent="toggleSchema(s)"
            >
              <td class="caret-col">
                <span class="caret" :class="{ open: expandedSchema === schemaKey(s) }">▸</span>
              </td>
              <td><code class="cell-code">{{ s.tool }}</code></td>
              <td v-if="showAgentColumn"><code class="cell-code">{{ s.agent }}</code></td>
              <td>
                <Badge :color="STATE_COLOR[s.state] || 'gray'" :label="stateLabel(s.state)" />
              </td>
              <td class="text-right tabular">{{ s.pending || '—' }}</td>
              <td class="text-right tabular text-muted">{{ s.ratified || '—' }}</td>
              <td class="text-muted">{{ s.overlay ? t('misc.schema_drift_view.yes') : '—' }}</td>
              <td class="text-muted text-xs">{{ s.last_drift_seen || '—' }}</td>
            </tr>

            <tr v-if="expandedSchema === schemaKey(s)" class="expansion-row">
              <td :colspan="showAgentColumn ? 8 : 7">
                <div class="expansion-clamp">
                <SchemaExpansionPanel
                  :s="s"
                  :active-tab="activeTab(s)"
                  :schema-doc="schemaBySchema[schemaKey(s)]"
                  :diff="diffBySchema[schemaKey(s)]"
                  :drifts="driftsBySchema[schemaKey(s)]"
                  :detail-by-id="detailById"
                  :detail-loading="detailLoading"
                  :expanded-drift="expandedDrift"
                  @set-tab="setTab(s, $event)"
                  @toggle-drift="toggleDrift($event)"
                  @ratify="ratify($event)"
                  @ignore="ignore($event)"
                  @discard="discard($event)"
                />
                </div>
              </td>
            </tr>
          </template>
        </tbody>
      </table>
    </Card>
  </div>
</template>

<style scoped>
/* Layout — KPI strip + banners ----------------------------------- */
.kpi-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(8.5rem, 1fr));
  gap: 0.75rem;
  margin-bottom: 1rem;
}
.stat-value--with-tag {
  display: inline-flex;
  align-items: baseline;
  gap: 0.5rem;
}

.banner {
  display: flex; align-items: center; gap: 0.625rem;
  padding: 0.5rem 0.875rem;
  border-radius: 0.5rem;
  font-size: 0.8125rem;
  margin-bottom: 1rem;
}
.banner-warn { background: var(--color-amber-50); color: var(--color-amber-800); border: 1px solid var(--color-amber-200); }
.banner-error { background: var(--color-red-50); color: var(--color-red-800); border: 1px solid var(--color-red-200); }

/* Kind switch (Tools | Hooks) — primary axis above the KPI strip. */
.kind-switch {
  display: inline-flex;
  margin-bottom: 1rem;
}

/* Agent tabs (All agents | claude | codex | …) — pill row that scopes the
   whole page to one agent. Replaces the old dropdown so switching back is
   always one click away. */
.agent-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
  margin-bottom: 1rem;
}

/* Toolbar -------------------------------------------------------- */
.toolbar-search .input { width: 18rem; max-width: 100%; }

/* Tables — column widths so expanded JSON can't reflow header cols. */
.schemas-tbl { table-layout: fixed; min-width: 44rem; }
.caret-col { width: 1.5rem; }

/* Direct-child selectors so these widths don't bleed into the
   findings-tbl that's nested inside an expansion row — without `>`
   the rules below match BOTH tables' th elements and squeeze the
   inner Actions column down to 7rem. */
.schemas-tbl > thead > tr > th:nth-child(3),
.schemas-tbl > thead > tr > th:nth-child(4),
.schemas-tbl > thead > tr > th:nth-child(5),
.schemas-tbl > thead > tr > th:nth-child(6),
.schemas-tbl > thead > tr > th:nth-child(7) { width: 7rem; }
.schemas-tbl > thead > tr > th:nth-child(8) { width: 11rem; }

.row-clickable { cursor: pointer; }

.caret {
  color: var(--color-slate-400); font-size: 0.75rem;
  transition: transform 120ms ease;
  display: inline-block;
}
.caret.open { transform: rotate(90deg); color: var(--color-blue-800); }

.tabular { font-variant-numeric: tabular-nums; }
.text-right { text-align: right; }
.text-muted { color: var(--color-slate-400); }

/* Expansion panel host — the inner content lives in SchemaExpansionPanel. */
.expansion-row > td {
  background: var(--color-slate-50);
  padding: 0 !important;
  border-bottom: 1px solid var(--color-slate-200);
}
/* Pin the panel to the scroller's visible box so its prose wraps at the
   viewport instead of the full table width on phones. */
.expansion-clamp {
  position: sticky;
  left: 0;
  max-width: calc(100vw - 3rem);
}
.expansion-row:hover { background: transparent; }
</style>

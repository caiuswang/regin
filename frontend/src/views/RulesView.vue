<script setup>
import { ref, onMounted, watch, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../utils/enumLabel.js'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Select from '../components/ui/Select.vue'
import Tabs from '../components/ui/Tabs.vue'

const route = useRoute()
const router = useRouter()
const i18n = useI18n()
const { t } = i18n

const data = ref(null)
const scriptsData = ref(null)
const repos = ref([])

const activeTab = computed(() => route.query.tab === 'scripts' ? 'scripts' : 'gritql')
const repoFilter = computed(() => route.query.repo || '')

const engineSummary = computed(() => {
  const engines = data.value?.engines || []
  if (!engines.length) return t('guidance.rules_view.no_engines')
  if (engines.length === 1) {
    const engine = engines[0]
    return t('guidance.rules_view.one_engine', { count: engine.rule_count, kind: engine.kind })
  }
  return t('guidance.rules_view.many_engines', { count: engines.length, total: data.value?.total || 0 })
})

function setTab(tab) {
  const q = { ...route.query, tab }
  if (tab === 'gritql') delete q.tab
  router.push({ query: q })
}

const TAB_OPTIONS = computed(() => [
  { value: 'gritql', label: t('guidance.rules_view.tab_rules', { n: data.value ? data.value.total : '…' }) },
  { value: 'scripts', label: t('guidance.rules_view.tab_scripts', { n: scriptsData.value ? scriptsData.value.total_scripts : '…' }) },
])

const tabModel = computed({
  get: () => activeTab.value,
  set: (v) => setTab(v),
})

const repoOptions = computed(() => [
  { value: '', label: t('guidance.rules_view.all_repos') },
  ...repos.value.map((r) => ({ value: r.name, label: r.name })),
])

async function loadGritql() {
  const by = route.query.by || 'guide'
  const repo = route.query.repo
  const repoArg = repo ? `&repo=${encodeURIComponent(repo)}` : ''
  data.value = await api.get(`/rules?by=${by}${repoArg}`)
}

async function loadScripts() {
  scriptsData.value = await api.get('/pattern-scripts')
}

async function loadRepos() {
  try {
    const resp = await api.get('/repos')
    repos.value = resp.repos || []
  } catch {
    repos.value = []
  }
}

function loadActive() {
  if (activeTab.value === 'gritql' && !data.value) loadGritql()
  if (activeTab.value === 'scripts' && !scriptsData.value) loadScripts()
}

onMounted(() => { loadActive(); loadRepos() })
watch(() => route.query.by, () => { data.value = null; loadGritql() })
watch(() => route.query.repo, () => { data.value = null; loadGritql() })
watch(activeTab, loadActive)

function setGroup(by) {
  router.push({ query: { ...route.query, by } })
}

function setRepo(repoName) {
  const q = { ...route.query }
  if (repoName) q.repo = repoName
  else delete q.repo
  router.push({ query: q })
}

function repoNameForId(projectId) {
  const match = repos.value.find(r => r.id === projectId)
  return match ? match.name : `repo#${projectId}`
}

function ruleScopeLabel(scope) {
  if (!scope) return null
  if (scope.global) return { color: 'gray', label: t('guidance.rules_view.scope_global') }
  if (scope.project_ids && scope.project_ids.length) {
    const names = scope.project_ids.map(repoNameForId).join(', ')
    return { color: 'blue', label: names }
  }
  return { color: 'yellow', label: t('guidance.rules_view.scope_undeployed') }
}

function fmtSize(bytes) {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`
}
</script>

<template>
  <div>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('guidance.rules_view.eyebrow') }}</div>
        <h1 class="page-title">{{ t('guidance.rules_view.title') }}</h1>
        <p class="page-subtitle">{{ t('guidance.rules_view.subtitle') }}</p>
      </div>
    </header>

    <Tabs v-model="tabModel" :tabs="TAB_OPTIONS" variant="segmented" class="mb-5" />

    <!-- GritQL tab -->
    <div v-if="activeTab === 'gritql'">
      <div v-if="!data" class="empty-state">{{ t('guidance.rules_view.loading_rules') }}</div>
      <div v-else>
        <i18n-t keypath="guidance.rules_view.loaded_summary" tag="p" class="page-subtitle mb-4" scope="global">
          <template #total><strong>{{ data.total }}</strong></template>
          <template #summary>{{ engineSummary }}</template>
        </i18n-t>

        <div v-if="data.engines?.length" class="mb-4 flex flex-wrap gap-2">
          <Badge
            v-for="engine in data.engines"
            :key="engine.id"
            color="blue"
            :label="`${engine.id} · ${engine.kind} · ${engine.rule_count}`"
          />
        </div>

        <div class="filter-row mb-4">
          <span class="filter-row-label">{{ t('guidance.rules_view.group_by') }}</span>
          <button type="button"
            class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
            :class="{ active: data.group_by === 'guide' }"
            @click="setGroup('guide')">{{ t('guidance.rules_view.group_pattern') }}</button>
          <button type="button"
            class="filter-chip focus-visible:outline-2 focus-visible:outline-blue-500"
            :class="{ active: data.group_by === 'layer' }"
            @click="setGroup('layer')">{{ t('guidance.rules_view.group_layer') }}</button>
          <span class="filter-row-label ml-4">{{ t('guidance.rules_view.repo') }}</span>
          <Select
            :model-value="repoFilter"
            :options="repoOptions"
            class="input filter-select"
            :aria-label="t('guidance.rules_view.filter_by_repo')"
            @update:model-value="setRepo($event)"
          />
        </div>

        <div v-for="[groupKey, groupRules] in data.grouped" :key="groupKey" class="mb-5">
          <Card :no-padding="true">
            <div class="card-group-header flex items-center justify-between">
              <h2 class="card-group-title">
                <router-link v-if="data.group_by === 'guide'" :to="`/patterns/${groupKey}`"
                  class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">{{ groupKey }}</router-link>
                <code v-else>{{ groupKey }}</code>
              </h2>
              <span class="text-xs text-slate-400 font-mono">{{ t('guidance.rules_view.rule_count', { n: groupRules.length }, groupRules.length) }}</span>
            </div>
            <table class="tbl">
              <thead>
                <tr>
                  <th>{{ t('guidance.rules_view.col_rule') }}</th><th>{{ t('guidance.rules_view.col_engine') }}</th><th>{{ t('guidance.rules_view.col_triggers') }}</th><th>{{ t('guidance.rules_view.col_severity') }}</th>
                  <th v-if="data.group_by === 'layer'">{{ t('guidance.rules_view.col_guide') }}</th>
                  <th v-else>{{ t('guidance.rules_view.col_layer') }}</th>
                  <th>{{ t('guidance.rules_view.col_summary') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="r in groupRules" :key="r.id" :class="{ 'opacity-40': r.disabled }">
                  <td>
                    <router-link :to="`/rules/${r.id}`"
                      class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                      <code class="break-all">{{ r.id }}</code>
                    </router-link>
                    <Badge v-if="r.disabled" color="gray" :label="t('guidance.rules_view.disabled')" class="ml-1" />
                  </td>
                  <td>
                    <div class="flex flex-wrap gap-1">
                      <Badge color="gray" :label="r.engine_kind || r.engine" />
                      <Badge
                        v-if="ruleScopeLabel(r.scope)"
                        :color="ruleScopeLabel(r.scope).color"
                        :label="ruleScopeLabel(r.scope).label"
                      />
                    </div>
                  </td>
                  <td>
                    <div class="flex flex-wrap gap-1">
                      <code v-for="t in r.triggers" :key="t" class="cell-code break-all">{{ t }}</code>
                    </div>
                  </td>
                  <td>
                    <Badge v-if="r.severity === 'error'" color="red" :label="enumLabel(i18n, 'severity', r.severity)" />
                    <Badge v-else-if="r.severity === 'warn'" color="yellow" :label="enumLabel(i18n, 'severity', r.severity)" />
                    <span v-else class="text-slate-500">{{ enumLabel(i18n, 'severity', r.severity) }}</span>
                  </td>
                  <td v-if="data.group_by === 'layer'">
                    <router-link v-if="r.guide_kind === 'pattern'" :to="`/patterns/${r.guide}`"
                      class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">{{ r.guide }}</router-link>
                    <router-link v-else-if="r.guide_kind === 'auto'" :to="`/skills/${r.guide}`"
                      class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">{{ r.guide }}</router-link>
                    <span v-else class="text-slate-500">{{ r.guide }}</span>
                  </td>
                  <td v-else><code class="cell-code">{{ r.layer }}</code></td>
                  <td class="text-slate-600">{{ r.summary }}</td>
                </tr>
              </tbody>
            </table>
          </Card>
        </div>
      </div>
    </div>

    <!-- Scripts tab -->
    <div v-else-if="activeTab === 'scripts'">
      <div v-if="!scriptsData" class="empty-state">{{ t('guidance.rules_view.loading_scripts') }}</div>
      <div v-else>
        <i18n-t keypath="guidance.rules_view.scripts_intro" tag="p" class="page-subtitle mb-4" scope="global">
          <template #scripts_dir><code>scripts/</code></template>
          <template #check><code>check_patterns.sh</code></template>
          <template #find><code>find_applicable_files.py</code></template>
          <template #promote><em>{{ t('guidance.rules_view.pattern_promote') }}</em></template>
        </i18n-t>

        <Card v-if="!scriptsData.patterns.length" class="empty-state">
          {{ t('guidance.rules_view.no_scripts') }}
        </Card>

        <div v-for="p in scriptsData.patterns" :key="p.slug" class="mb-5">
          <Card :no-padding="true">
            <div class="card-group-header flex items-center justify-between">
              <h2 class="card-group-title">
                <router-link :to="`/patterns/${p.slug}`"
                  class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">{{ p.title }}</router-link>
                <code class="cell-code ml-2">{{ p.slug }}</code>
              </h2>
              <div class="flex gap-1 items-center">
                <Badge v-if="p.has_grit_rules" color="blue" :label="t('guidance.rules_view.runner_on_promote')" />
                <span class="text-xs text-slate-400 ml-2 font-mono">
                  {{ t('guidance.rules_view.script_count', { n: p.own_scripts.length }, p.own_scripts.length) }}
                </span>
              </div>
            </div>
            <table class="tbl">
              <thead>
                <tr><th>{{ t('guidance.rules_view.col_file') }}</th><th>{{ t('guidance.rules_view.col_language') }}</th><th>{{ t('guidance.rules_view.col_size') }}</th></tr>
              </thead>
              <tbody>
                <tr v-for="s in p.own_scripts" :key="s.name">
                  <td><code class="cell-code break-all">{{ s.name }}</code></td>
                  <td><Badge color="gray" :label="s.language" /></td>
                  <td class="text-slate-500 text-xs font-mono">{{ fmtSize(s.size) }}</td>
                </tr>
              </tbody>
            </table>
          </Card>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.filter-row {
    display: flex;
    align-items: center;
    gap: 0.375rem;
    flex-wrap: wrap;
}

.filter-row-label {
    font-size: 0.75rem;
    color: var(--color-slate-500);
    margin-right: 0.25rem;
}

.filter-select {
    width: auto;
    font-size: 0.75rem;
    padding: 0.25rem 1.75rem 0.25rem 0.5rem;
    min-width: 9rem;
    max-width: 14rem;
}

/* Rules wrap to multiple lines (id, stacked engine/scope badges, triggers,
   summary), so top-align cells instead of the global .tbl middle default. */
.tbl td {
    vertical-align: top;
}

/* Floor for the rule-id / script-name column: without it, table auto-layout
   crushes the break-all id to one character per line on a phone instead of
   letting the Card's overflow-x-auto scroll. */
.tbl td:first-child,
.tbl th:first-child {
    min-width: 11rem;
}
</style>

<script setup>
import { ref, onMounted, watch, computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import Input from '../components/ui/Input.vue'
import Checkbox from '../components/ui/Checkbox.vue'
import PatternFolderImportModal from '../components/PatternFolderImportModal.vue'
import PatternCreateForm from '../components/PatternCreateForm.vue'
import PatternTagPanel from '../components/PatternTagPanel.vue'
import SkillCoverageBadges from '../components/SkillCoverageBadges.vue'
import { useFlash } from '../composables/useFlash'
import { useFeatures } from '../composables/useFeatures'
import { useSkillImport } from '../composables/useSkillImport'

const { t } = useI18n()
const { flash } = useFlash()
const { features } = useFeatures()
const route = useRoute()
const router = useRouter()
const data = ref(null)
const loading = ref(true)
const showCreate = ref(false)
const showCategoryFilter = ref(false)
const showTagFilter = ref(false)

// EXPERIMENTAL — SkillRouter dense routing
const denseOn = ref(false)
const denseQuery = ref('')
const denseResults = ref([])
const denseScoreKind = ref(null)
const denseLoading = ref(false)
const denseError = ref(null)
const coverage = ref(null)
const reindexing = ref(false)

async function runDenseSearch() {
  const q = denseQuery.value.trim()
  if (!q) { denseResults.value = []; denseError.value = null; return }
  denseLoading.value = true
  denseError.value = null
  try {
    const params = new URLSearchParams({ q, top_k: '20' })
    const payload = await api.get('/patterns/route?' + params.toString())
    denseResults.value = payload.docs || []
    denseScoreKind.value = payload.score_kind
    if (payload.hint) denseError.value = payload.hint
  } catch (e) {
    denseError.value = e?.message || t('guidance.patterns_view.dense_failed')
    denseResults.value = []
  } finally {
    denseLoading.value = false
  }
}

async function loadCoverage() {
  try {
    coverage.value = await api.get('/patterns/embedding-coverage')
  } catch {
    coverage.value = null
  }
}

async function reindex() {
  reindexing.value = true
  try {
    const res = await api.post('/patterns/reindex', {})
    if (res?.ok) flash(t('guidance.patterns_view.reembedding'))
    // Poll once after a short delay so the chip reflects new state.
    setTimeout(loadCoverage, 5000)
  } catch (e) {
    flash(e?.message || t('guidance.patterns_view.reindex_failed'), 'error')
  } finally {
    reindexing.value = false
  }
}

function coverageTitle(c) {
  let title = t('guidance.patterns_view.coverage_title', { embedded: c.embedded, total: c.total })
  if (c.unembedded) title += t('guidance.patterns_view.coverage_title_unembedded', { n: c.unembedded })
  if (c.stale) title += t('guidance.patterns_view.coverage_title_stale', { n: c.stale })
  return title
}

const coverageHasDrift = computed(() => {
  const c = coverage.value
  if (!c) return false
  return (c.unembedded || 0) > 0 || (c.stale || 0) > 0
})

const denseActive = computed(() => features.experimental_dense_search && denseOn.value)
const visibleDocs = computed(() => denseActive.value ? denseResults.value : (data.value?.docs || []))

async function load() {
  loading.value = true
  const params = new URLSearchParams()
  if (route.query.tag) params.set('tag', route.query.tag)
  if (route.query.category) params.set('category', route.query.category)
  const qs = params.toString()
  data.value = await api.get('/patterns' + (qs ? '?' + qs : ''))
  loading.value = false
}

onMounted(load)
watch(() => route.query, load)
watch(() => denseOn.value && features.experimental_dense_search, (on) => {
  if (on) loadCoverage()
})

const {
  importDragging,
  importUploading,
  importInput,
  conflictVisible,
  conflictMsg,
  conflictRenaming,
  conflictNewSlug,
  doImport,
  conflictOverwrite,
  conflictRename,
  conflictCancel,
  onImportPick,
  onImportDrop,
} = useSkillImport()

const activeFilterCount = computed(() => {
  if (!data.value) return 0
  return (data.value.tag_filter ? 1 : 0) + (data.value.cat_filter ? 1 : 0)
})

function toggleTagFilter() {
  showTagFilter.value = !showTagFilter.value
}

function onTagDeleted(name) {
  if (data.value) data.value.tags = (data.value.tags || []).filter((tag) => tag.name !== name)
}

function onTagRenamed(oldName, newName) {
  const renamed = (data.value?.tags || []).find((tag) => tag.name === oldName)
  if (renamed) renamed.name = newName
}

// Batch-import-from-folder modal — state lives in PatternFolderImportModal.
const folderVisible = ref(false)

function setFilter(key, value) {
  const q = {}
  if (value) q[key] = value
  router.push({ query: q })
}

function clearFilters() {
  router.push({ query: {} })
}

// Dense search includes wiki rows (source_kind='wiki') from
// `regin route`. Their slug is `wiki/<repo>/<topic-id>` and they have
// no pattern detail page — clicking should jump to the topics
// workspace scoped to that topic, where the wiki preview already
// lives. Pattern rows route to /patterns/<slug> as before.
function linkFor(d) {
  if (d.source_kind === 'wiki' && d.repo_name) {
    const topicId = (d.slug || '').split('/').slice(2).join('/') || ''
    return {
      path: `/repos/${d.repo_name}/topics`,
      query: { tab: 'wiki', topic: topicId },
    }
  }
  return `/patterns/${d.slug}`
}

const skillBadge = {
  in_sync: { color: 'green', labelKey: 'deployed', scope: 'global' },
  drifted: { color: 'yellow', labelKey: 'out_of_sync', scope: 'global' },
  source_only: { color: 'purple', labelKey: 'not_deployed' },
  project_only: { color: 'green', labelKey: 'deployed', scope: 'project' },
  deployed_only: { color: 'blue', labelKey: 'orphan' },
}

function skillStateLabel(state) {
  const key = skillBadge[state]?.labelKey
  return key ? t(`guidance.patterns_view.skill_state.${key}`) : state
}
</script>

<template>
  <!-- Folder-import modal lives OUTSIDE the loading v-if/v-else: a successful
       batch import calls @imported="load", which flips `loading` and would
       otherwise unmount the modal's child scope and wipe its results table.
       It teleports to body and is internally v-if="visible"-gated, so its
       position here is cosmetically irrelevant. -->
  <PatternFolderImportModal v-model:visible="folderVisible" @imported="load" />
  <div v-if="loading" class="empty-state">{{ t('guidance.patterns_view.loading') }}</div>
  <div v-else>
    <!-- The identity and the tab strip belong to the Library shell; this view
         owns only the facts about its own list — the active filters — plus
         its actions, which stand in the shell's header. The row count already
         stands in the filter row below; repeating it here says it twice. -->
    <Teleport defer to="#library-actions">
      <Badge v-if="data.tag_filter" color="blue" :label="t('guidance.patterns_view.tag_badge', { tag: data.tag_filter })" />
      <Badge v-if="data.cat_filter" color="purple" :label="data.cat_filter" />
      <Button
        variant="secondary"
        :aria-label="t('guidance.patterns_view.batch_import')"
        @click="folderVisible = true"
      >
        <Icon name="folder-plus" :size="14" />
        {{ t('guidance.patterns_view.batch_import') }}
      </Button>
      <Button
        variant="primary"
        @click="showCreate = true"
      >
        <Icon name="plus" :size="14" />
        <span>{{ t('guidance.patterns_view.new_pattern') }}</span>
      </Button>
      <input ref="importInput" type="file" webkitdirectory multiple :aria-label="t('guidance.patterns_view.import_folder_aria')" class="hidden" @change="onImportPick">
    </Teleport>

    <!-- Filter row -->
    <div class="filter-row">
      <button
        type="button"
        class="filter-toggle focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ 'is-open': showCategoryFilter }"
        @click="showCategoryFilter = !showCategoryFilter"
      >
        <Icon name="filter" :size="13" />
        {{ t('guidance.patterns_view.category') }}
        <span v-if="data.cat_filter" class="filter-toggle-count">1</span>
      </button>
      <button
        type="button"
        class="filter-toggle focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="{ 'is-open': showTagFilter }"
        @click="toggleTagFilter"
      >
        <Icon name="tag" :size="13" />
        {{ t('guidance.patterns_view.tags') }}
        <span class="filter-toggle-count">{{ data.tags.length }}</span>
      </button>
      <button
        v-if="activeFilterCount"
        type="button"
        class="filter-clear focus-visible:outline-2 focus-visible:outline-blue-500"
        @click="clearFilters"
      >
        {{ t('common.list_toolbar.clear_filters') }}
      </button>
      <span class="toolbar-count">{{ t('guidance.patterns_view.pattern_count', { n: visibleDocs.length }, visibleDocs.length) }}</span>

      <template v-if="features.experimental_dense_search">
        <span class="dense-toggle">
          <Checkbox v-model="denseOn" :label="t('guidance.patterns_view.dense_search')" :aria-label="t('guidance.patterns_view.dense_toggle_aria')" />
          <Badge color="amber" :label="t('guidance.patterns_view.experimental')" />
        </span>
        <span
          v-if="denseOn && coverage"
          class="coverage-chip"
          :class="{ 'has-drift': coverageHasDrift }"
          :title="coverageTitle(coverage)"
        >
          {{ t('guidance.patterns_view.coverage_embedded', { embedded: coverage.embedded, total: coverage.total }) }}
          <template v-if="coverageHasDrift">
            · <span class="coverage-drift">{{ t('guidance.patterns_view.coverage_stale', { n: (coverage.unembedded || 0) + (coverage.stale || 0) }) }}</span>
            <button
              type="button"
              class="coverage-reembed focus-visible:outline-2 focus-visible:outline-blue-500"
              :disabled="reindexing"
              @click="reindex"
            >{{ reindexing ? t('guidance.patterns_view.starting') : t('guidance.patterns_view.reembed') }}</button>
          </template>
        </span>
        <Input
          v-if="denseOn"
          v-model="denseQuery"
          type="search"
          :aria-label="t('guidance.patterns_view.dense_query_aria')"
          :placeholder="t('guidance.patterns_view.dense_placeholder')"
          class="dense-input focus-visible:outline-2 focus-visible:outline-blue-500"
          @keyup.enter="runDenseSearch"
        />
        <Button
          v-if="denseOn"
          variant="secondary"
          :disabled="denseLoading || !denseQuery.trim()"
          @click="runDenseSearch"
        >
          {{ denseLoading ? t('guidance.patterns_view.routing') : t('guidance.patterns_view.route') }}
        </Button>
      </template>
    </div>
    <div v-if="denseActive && denseError" class="text-amber-700 text-sm mb-2">{{ denseError }}</div>

    <div v-if="showCategoryFilter" class="filter-bar mb-3">
      <span class="filter-chip" :class="{ active: !data.cat_filter }" @click="setFilter('category', null)">{{ t('guidance.patterns_view.all') }}</span>
      <span v-for="c in data.categories" :key="c" class="filter-chip" :class="{ active: data.cat_filter === c }" @click="setFilter('category', c)">{{ c }}</span>
    </div>
    <PatternTagPanel
      v-if="showTagFilter"
      :tags="data.tags || []"
      :tag-filter="data.tag_filter"
      @filter="(name) => setFilter('tag', name)"
      @deleted="onTagDeleted"
      @renamed="onTagRenamed"
    />

    <!-- Drop zone wrapper -->
    <aside
      class="drop-zone"
      :class="{ 'is-dragging': importDragging }"
      :aria-label="t('guidance.patterns_view.drop_zone_aria')"
      @dragenter.prevent="importDragging = true"
      @dragover.prevent="importDragging = true"
      @dragleave.prevent="importDragging = false"
      @drop.prevent="onImportDrop"
    >
      <div v-if="!showCreate" class="drop-target">
        <Icon name="upload" :size="22" class="drop-target-icon" />
        <div class="drop-target-copy">
          <p class="drop-target-title">{{ importUploading ? t('guidance.patterns_view.importing') : t('guidance.patterns_view.drop_title') }}</p>
          <i18n-t keypath="guidance.patterns_view.drop_hint" tag="p" class="drop-target-hint" scope="global">
            <template #folder><strong>{{ t('guidance.patterns_view.drop_hint_folder') }}</strong></template>
            <template #scripts><code>scripts/</code></template>
            <template #references><code>references/</code></template>
            <template #zip><code>.zip</code></template>
            <template #skill_md><code>SKILL.md</code></template>
          </i18n-t>
        </div>
        <button
          type="button"
          class="drop-browse focus-visible:outline-2 focus-visible:outline-blue-500"
          :disabled="importUploading"
          :aria-label="t('guidance.patterns_view.browse_aria')"
          @click="importInput?.click()"
        >
          {{ t('guidance.patterns_view.browse') }}
        </button>
      </div>

      <PatternCreateForm v-if="showCreate" :tags="data?.tags" @close="showCreate = false" />
    </aside>

    <!-- Conflict dialog -->
    <Teleport to="body">
      <aside
        v-if="conflictVisible"
        class="modal-overlay"
        role="dialog"
        aria-modal="true"
        aria-labelledby="pattern-conflict-title"
        @click.self="conflictCancel"
        @keydown.esc="conflictCancel"
      >
        <div class="modal-card">
          <div class="modal-body">
            <h2 id="pattern-conflict-title" class="modal-title">{{ t('guidance.patterns_view.conflict_title') }}</h2>
            <p class="modal-text">{{ conflictMsg }}</p>
            <div v-if="conflictRenaming" class="mt-3">
              <label class="block text-sm font-medium text-slate-700 mb-1">{{ t('guidance.patterns_view.new_slug') }}</label>
              <Input v-model="conflictNewSlug" type="text" :aria-label="t('guidance.patterns_view.new_slug')" :placeholder="t('guidance.patterns_view.new_slug_placeholder')"
                class="font-mono focus-visible:outline-2 focus-visible:outline-blue-500"
                @keydown.enter.prevent="conflictRename" />
            </div>
          </div>
          <div class="modal-footer">
            <Button variant="secondary" @click="conflictCancel">{{ t('common.actions.cancel') }}</Button>
            <Button v-if="!conflictRenaming" variant="secondary" @click="conflictRenaming = true">{{ t('guidance.patterns_view.rename') }}</Button>
            <Button v-if="conflictRenaming" variant="primary" @click="conflictRename">{{ t('guidance.patterns_view.import_as_new') }}</Button>
            <Button variant="danger" @click="conflictOverwrite">{{ t('guidance.patterns_view.overwrite') }}</Button>
          </div>
        </div>
      </aside>
    </Teleport>

    <!-- Pattern list -->
    <div v-if="!visibleDocs.length" class="card empty-state">
      <p class="mb-2 text-slate-600 text-sm">
        <template v-if="denseActive">{{ t('guidance.patterns_view.no_dense_results') }}</template>
        <template v-else>{{ t('guidance.patterns_view.no_match') }}</template>
      </p>
      <Button v-if="activeFilterCount && !denseActive" variant="secondary" @click="clearFilters">{{ t('common.list_toolbar.clear_filters') }}</Button>
    </div>
    <Card v-else :no-padding="true">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead>
          <tr>
            <th v-if="denseActive">{{ t('guidance.patterns_view.col.score') }}</th>
            <th>{{ t('guidance.patterns_view.col.title') }}</th>
            <th>{{ t('guidance.patterns_view.col.category') }}</th>
            <th>{{ t('guidance.patterns_view.col.tags') }}</th>
            <th class="hidden sm:table-cell">{{ t('guidance.patterns_view.col.skill_state') }}</th>
            <th class="hidden sm:table-cell">{{ t('guidance.patterns_view.col.skill_scope') }}</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="d in visibleDocs" :key="d.slug">
            <td v-if="denseActive" class="font-mono text-[12px] text-slate-600 whitespace-nowrap">
              {{ d.score?.toFixed(3) }}
            </td>
            <td>
              <router-link :to="linkFor(d)"
                class="table-link focus-visible:outline-2 focus-visible:outline-blue-500">
                {{ d.title }}
              </router-link>
              <div v-if="d.header" class="text-[11px] text-slate-500 mt-0.5 font-mono">
                {{ d.header }}
              </div>
              <div v-if="data.skill_states[d.slug]" class="mt-1 sm:hidden">
                <Badge :color="skillBadge[data.skill_states[d.slug]]?.color || 'gray'"
                       :label="skillStateLabel(data.skill_states[d.slug])" />
              </div>
            </td>
            <td><Badge color="purple" :label="d.category" /></td>
            <td>
              <span class="inline-flex flex-wrap gap-1">
                <Badge v-for="tag in (d.tag_names || '').split(', ').filter(Boolean)" :key="tag" color="gray" :label="tag" />
              </span>
            </td>
            <td class="hidden sm:table-cell whitespace-nowrap">
              <template v-if="data.skill_states[d.slug]">
                <Badge :color="skillBadge[data.skill_states[d.slug]]?.color || 'gray'"
                       :label="skillStateLabel(data.skill_states[d.slug])" />
              </template>
            </td>
            <td class="hidden sm:table-cell whitespace-nowrap">
              <SkillCoverageBadges v-if="data.skill_coverage?.[d.slug]"
                :coverage="data.skill_coverage[d.slug]" :providers="data.coverage_providers || []" />
              <span v-else class="text-slate-400 text-[12px]">—</span>
            </td>
          </tr>
        </tbody>
      </table>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.filter-row {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    margin-bottom: 0.75rem;
    flex-wrap: wrap;
}

.filter-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.375rem;
    padding: 0.4375rem 0.75rem;
    font-size: 0.8125rem;
    font-weight: 500;
    color: var(--color-slate-600);
    background: var(--color-white);
    border: 1px solid var(--color-slate-200);
    border-radius: 0.625rem;
    cursor: pointer;
    transition: background-color 150ms, color 150ms, border-color 150ms;
}

.filter-toggle:hover { background: var(--color-slate-50); color: var(--color-slate-900); }
.filter-toggle.is-open { background: var(--color-blue-50); color: var(--color-blue-800); border-color: var(--color-blue-200); }

.filter-toggle-count {
    font-size: 0.625rem;
    padding: 0.0625rem 0.375rem;
    border-radius: 9999px;
    background: var(--color-slate-100);
    color: var(--color-slate-500);
    font-weight: 600;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.filter-toggle.is-open .filter-toggle-count { background: var(--color-blue-100); color: var(--color-blue-800); }

.filter-clear {
    font-size: 0.75rem;
    color: var(--color-slate-500);
    background: transparent;
    border: 0;
    cursor: pointer;
    padding: 0.25rem 0.5rem;
    border-radius: 0.375rem;
}

.filter-clear:hover { color: var(--color-blue-800); text-decoration: underline; }


.drop-zone {
    margin-bottom: 1rem;
}

.drop-target {
    display: flex;
    align-items: center;
    gap: 0.875rem;
    border: 1.5px dashed var(--color-slate-300);
    border-radius: 0.75rem;
    background: var(--color-slate-50);
    padding: 0.875rem 1.25rem;
    transition: background-color 150ms, border-color 150ms;
}

.drop-zone.is-dragging .drop-target {
    background: var(--color-blue-50);
    border-color: var(--color-blue-500);
}

.drop-target-icon {
    flex: none;
    color: var(--color-slate-400);
    transition: color 150ms;
}

.drop-zone.is-dragging .drop-target-icon {
    color: var(--color-blue-500);
}

.drop-target-copy {
    flex: 1 1 auto;
    min-width: 0;
}

.drop-target-title {
    font-size: 0.8125rem;
    font-weight: 600;
    color: var(--color-slate-700);
}

.drop-target-hint {
    font-size: 0.75rem;
    color: var(--color-slate-400);
    line-height: 1.6;
    margin-top: 0.125rem;
}

.drop-target-hint code {
    font-size: 0.6875rem;
    background: var(--color-slate-100);
    color: var(--color-slate-600);
    padding: 0.0625rem 0.3125rem;
    border-radius: 0.25rem;
}

.drop-browse {
    flex: none;
    font-size: 0.75rem;
    font-weight: 500;
    color: var(--color-blue-600);
    background: none;
    border: none;
    cursor: pointer;
    padding: 0.25rem 0.375rem;
    border-radius: 0.375rem;
    transition: background-color 150ms, color 150ms;
}

.drop-browse:hover:not(:disabled) {
    color: var(--color-blue-700);
    background: var(--color-blue-50);
}

.drop-browse:disabled {
    color: var(--color-slate-400);
    cursor: default;
}

.input {
    width: 100%;
    border: 1px solid var(--color-slate-200);
    background: var(--color-white);
    border-radius: 0.5rem;
    padding: 0.5rem 0.75rem;
    font-size: 0.8125rem;
    color: var(--color-slate-900);
    outline: none;
    transition: border-color 150ms, box-shadow 150ms;
}

.input:focus {
    border-color: var(--color-blue-500);
    box-shadow: 0 0 0 3px rgba(59, 130, 246, 0.15);
}

/* Modal */
.modal-overlay {
    position: fixed;
    inset: 0;
    background: rgba(15, 23, 42, 0.4);
    backdrop-filter: blur(4px);
    z-index: 50;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 1rem;
}

.modal-card {
    background: var(--color-white);
    border-radius: 1rem;
    max-width: 28rem;
    width: 100%;
    box-shadow: 0 24px 64px rgba(15, 23, 42, 0.25);
    overflow: hidden;
}

.modal-body { padding: 1.25rem 1.25rem 1rem; }

.modal-title {
    font-size: 1rem;
    font-weight: 600;
    color: var(--color-slate-900);
    margin-bottom: 0.375rem;
}

.modal-text { font-size: 0.875rem; color: var(--color-slate-500); }

.modal-footer {
    display: flex;
    justify-content: flex-end;
    gap: 0.5rem;
    padding: 0.75rem 1.25rem 1rem;
    border-top: 1px solid var(--color-slate-100);
}

.dense-toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.375rem;
    margin-left: auto;
    font-size: 0.8125rem;
    color: var(--color-slate-600);
    cursor: pointer;
    user-select: none;
}

.dense-input {
    flex: 1 1 18rem;
    min-width: 12rem;
    max-width: 28rem;
}

.coverage-chip {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
    font-size: 0.6875rem;
    color: var(--color-slate-600);
    background: var(--color-slate-100);
    border-radius: 9999px;
    padding: 0.125rem 0.5rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}

.coverage-chip.has-drift {
    background: var(--color-amber-100);
    color: var(--color-amber-800);
}

.coverage-drift { font-weight: 600; }

.coverage-reembed {
    font-size: 0.6875rem;
    color: var(--color-blue-800);
    background: transparent;
    border: 0;
    cursor: pointer;
    padding: 0 0.25rem;
    text-decoration: underline;
}

.coverage-reembed:disabled { color: var(--color-slate-400); cursor: default; text-decoration: none; }

</style>

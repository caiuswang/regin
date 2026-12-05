<script setup>
// The pipeline's one workbench: Overview, Features and Tasks behind a one-line
// header. Defects and projects are not tabs — defects are reached from the
// Overview's "Needs a decision", the Features triage rail and expanded feature
// rows; projects from the chip's picker and the Overview's Projects panel.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ProjectPicker from '../components/pipeline/ProjectPicker.vue'
import { usePipelineHeader } from '../composables/usePipelineHeader'
import { usePipelineCounts, usePipelineUpdatedAt } from '../composables/usePipelineCounts'
import { usePipelineTabState } from '../composables/usePipelineTabState'
import { usePipelineScope, persistScope, publishShellScope, scopeQuery, storedScope,
  SCOPE_ALL, SCOPE_NONE, isWorkspaceScope, workspaceIdOf }
  from '../composables/usePipelineScope'
import { useProjects } from '../composables/useProjects'
import { useWorkspaces } from '../composables/useWorkspaces'
import { useTaskShortcuts } from '../composables/useTaskShortcuts'
import { useBreakpoint } from '../composables/useBreakpoint'
import { usePipelineCreate } from '../composables/usePipelineCreate'
import { invalidatePipelineCounts } from '../composables/usePipelineCounts'
import { usePipelineLive } from '../composables/usePipelineEvents'
import { TASK_CAPTURED_EVENT } from '../composables/useQuickCapture.js'
import { useFlash } from '../composables/useFlash'
import { usePipelineTheme, useShellTheme } from '../composables/usePipelineTheme'
import PipelineThemeSwitch from '../components/pipeline/PipelineThemeSwitch.vue'
import api from '../api'
import { useWorkbenchSlot } from '../composables/useWorkbenchLayout.js'
import { extensionTitle, isCoreId, splitId } from '../workbench/runtime.js'
import TaskComposerDialog from '../components/tasks/TaskComposerDialog.vue'
import NewFeatureDialog from '../components/features/NewFeatureDialog.vue'
import NewDefectDialog from '../components/defects/NewDefectDialog.vue'

const route = useRoute()
const router = useRouter()
const { t } = useI18n()

const TABS = [
  { id: 'core.overview', path: '/overview', key: 'overview', labelKey: 'pipeline.pipeline_view.tab.overview', counted: false },
  // Defects are reached from the triage rail, so their pages light Features.
  { id: 'core.features', path: '/features', key: 'features', labelKey: 'pipeline.pipeline_view.tab.features', counted: true, also: ['/defects'] },
  { id: 'core.tasks', path: '/tasks', key: 'tasks', labelKey: 'pipeline.pipeline_view.tab.tasks', counted: true },
]

function isActive(tab) {
  const p = route.path
  return p === tab.path || p.startsWith(`${tab.path}/`)
    || (tab.also || []).some(prefix => p.startsWith(prefix))
}

const onTab = computed(() => TABS.some(tab => tab.path === route.path))
const onList = computed(() => onTab.value || route.path === '/defects')
// The All-defects list is themed with the tabs (it lights Features), and so are
// a project's settings page, a feature's two readings, a task's page and a
// defect's page.
const THEMED_PAGES = ['project-manage', 'feature-ledger', 'feature-workbench', 'task-detail', 'defect-detail']
const themed = computed(() => onList.value || THEMED_PAGES.includes(route.name))
const { ready: themeReady } = usePipelineTheme()
// A detail route is a page of its own, not a tab: it keeps the strip above it
// but must never be cached, or two ids would share one mount.
const CACHED_TABS = ['OverviewView', 'FeaturesView', 'TasksView']

const header = usePipelineHeader(() => route.path)
const { scope, setScope, restoreStored } = usePipelineScope()
const { counts, error: countsError, load: loadCounts, revision: countsRevision }
  = usePipelineCounts()
const updatedAt = usePipelineUpdatedAt()
const { queryFor } = usePipelineTabState(p => TABS.some(tab => tab.path === p))
const { items: projects, ensure: ensureProjects } = useProjects()
const { items: workspaces, ensure: ensureWorkspaces } = useWorkspaces()
const { isMdUp } = useBreakpoint()

const isLegalScope = v => v === SCOPE_NONE || /^\d+$/.test(v) || isWorkspaceScope(v)
// `/defects` is not a tab, but its list is filtered by `?project=`, so the chip
// over it has to name that same scope.
const readsQuery = onList
// A detail page has no `?project=` of its own, so the strip beside it carries
// the scope a list was last left under in this visit (a URL-only scope is
// never persisted), else the stored one.
const lastScoped = ref(null)
watch([readsQuery, scope], ([scoped, value]) => { if (scoped) lastScoped.value = value },
  { immediate: true })
const carried = computed(() => {
  if (readsQuery.value) return scope.value
  const candidate = lastScoped.value || storedScope()
  return isLegalScope(candidate) ? candidate : SCOPE_ALL
})

// The project whose layout may name the shell's default theme: a project's own
// settings page names it, everywhere else the scope the strip carries.
const themeProject = computed(() => (route.name === 'project-manage'
  ? route.params.id : carried.value))
useShellTheme(() => themed.value, () => themeProject.value)

const scopeLabel = computed(() => {
  const s = carried.value
  if (s === SCOPE_ALL) return t('pipeline.pipeline_view.scope.all')
  if (s === SCOPE_NONE) return t('pipeline.pipeline_view.scope.none')
  const wsId = workspaceIdOf(s)
  if (wsId != null) return workspaces.value.find(w => w.id === wsId)?.name || t('pipeline.pipeline_view.scope.workspace', { id: wsId })
  return projects.value.find(p => String(p.id) === s)?.name || t('pipeline.pipeline_view.scope.project', { id: s })
})

// A detail page is one row, and a row does not change project with the
// scope — so a new scope on a detail leaves for the list it belongs to.
function parentList(path) {
  if (path.startsWith('/defects')) return '/defects'
  const tab = TABS.find(each => path.startsWith(`${each.path}/`))
  return tab ? tab.path : '/overview'
}

function pickScope(next) {
  if (readsQuery.value) {
    setScope(next)
    return
  }
  persistScope(next)
  const path = parentList(route.path)
  router.push({ path, query: queryFor(path, scopeQuery(next)) })
}

function tabTo(tab) {
  return { path: tab.path, query: queryFor(tab.path, scopeQuery(carried.value)) }
}

function tabCount(tab) {
  const n = counts.value?.[tab.key]
  return tab.counted && Number.isFinite(n) ? n : null
}

// The strip is the `pipeline.tab` slot. Hiding a tab drops only its link:
// every TABS route still resolves, lights and counts as a tab — hiding is
// presentation, not authorization (I7).
const tabSlot = useWorkbenchSlot('pipeline.tab', carried)
// An extension's tab links to its page at `/x/<ext>/<key>`, outside this shell.
function extensionTab(id) {
  const [ext, key] = splitId(id)
  return { id, path: `/x/${ext}/${key}`, key: id, label: extensionTitle(id), counted: false }
}
const shownTabs = computed(() => tabSlot.order.value
  .map(id => (isCoreId(id) ? TABS.find(tab => tab.id === id) : extensionTab(id))).filter(Boolean))

const subline = computed(() => header.value?.subline || '')

const now = ref(Date.now())
const clock = setInterval(() => { now.value = Date.now() }, 30000)
onBeforeUnmount(() => clearInterval(clock))
const updatedLabel = computed(() => {
  if (!updatedAt.value) return ''
  const min = Math.floor((now.value - updatedAt.value) / 60000)
  if (min < 1) return t('pipeline.pipeline_view.updated.just_now')
  if (min < 60) return t('pipeline.pipeline_view.updated.minutes', { n: min })
  return t('pipeline.pipeline_view.updated.hours', { n: Math.floor(min / 60) })
})

const picker = ref(null)
useTaskShortcuts({ p: () => picker.value?.open() })

// The three create dialogs live here, not in the tabs, so every tab's "New ▾"
// reaches every kind. Each prefills from the scope the strip names.
const { creating, opening, prefill, openCreate, announceCreated } = usePipelineCreate()
const { flash } = useFlash()
const canWrite = computed(() => api.getStoredUser()?.role !== 'viewer')
const createProject = computed(() => {
  const feature = prefill.value?.feature
  const project = feature && 'project_id' in feature ? feature.project_id : carried.value
  return /^\d+$/.test(String(project)) ? String(project) : ''
})
function dialog(kind) {
  return computed({
    get: () => creating.value === kind,
    set: (v) => { if (v) openCreate(kind); else if (creating.value === kind) creating.value = null },
  })
}
const seeds = ref({})
watch(opening, () => { seeds.value = {} })
function switchCreate({ kind, title, body }) {
  if (kind === creating.value) return
  if (!seeds.value[kind]) seeds.value[kind] = { title, body }
  creating.value = kind
}
const taskOpen = dialog('task')
const featureOpen = dialog('feature')
const defectOpen = dialog('defect')

function taskCreated(task) {
  invalidatePipelineCounts()
  announceCreated('task', task.id)
  // The Tasks feed already listens for a capture; a created task is one.
  window.dispatchEvent(new CustomEvent(TASK_CAPTURED_EVENT, { detail: { id: task.id } }))
  flash(t('pipeline.pipeline_view.flash.task_created', { id: task.id }), 'success',
    { link: { to: `/tasks/${task.id}`, label: t('common.actions.open') } })
}

function featureDeclared(ledger) {
  invalidatePipelineCounts()
  if (!ledger?.id) return
  flash(t('pipeline.pipeline_view.flash.feature_declared', { id: ledger.id }), 'success',
    { link: { to: `/features/${ledger.id}`, label: t('common.actions.open') } })
  // Declared from the list, it lands in the list (R5.4); from anywhere else
  // the list is not on screen, so the new feature's page is the place to be.
  if (route.path === '/features') announceCreated('feature', ledger.id)
  else router.push(`/features/${ledger.id}`)
}

function defectCreated({ defect, outcome }) {
  invalidatePipelineCounts()
  announceCreated('defect', defect.id)
  const verb = outcome === 'deduped' ? 'matched' : 'reported'
  const where = defect.feature_id ? 'on_feature' : 'in_triage'
  flash(t(`pipeline.pipeline_view.flash.defect_${verb}_${where}`, { id: defect.id, feature: defect.feature_id }),
    'success', { link: { to: `/defects/${defect.id}`, label: t('common.actions.open') } })
}

onMounted(() => {
  ensureProjects()
  ensureWorkspaces()
  if (onTab.value) restoreStored(isLegalScope)
})
watch(carried, (s) => { loadCounts(s); publishShellScope(s) }, { immediate: true })
onBeforeUnmount(() => publishShellScope(null))
// A tab writing a row is what makes its own count wrong, and the tab has no
// way to reach this header. It bumps a revision instead.
watch(countsRevision, () => loadCounts(carried.value))
usePipelineLive(() => loadCounts(carried.value))
</script>

<template>
  <div class="pl-shell" data-pl-part="shell">
    <header class="pl-head" data-testid="pipeline-header" data-pl-part="head">
      <div class="pl-head__row">
        <div class="pl-head__title">
          <h1 class="page-title" data-pl-part="title">{{ t('pipeline.pipeline_view.title') }}</h1>
          <ProjectPicker
            ref="picker"
            :scope="carried"
            :label="scopeLabel"
            :compact="!isMdUp"
            @select="pickScope"
          />
        </div>
        <span v-if="subline && isMdUp" class="pl-subline" data-testid="pipeline-subline" data-pl-part="meta-label">{{ subline }}</span>
        <span class="pl-spacer" />
        <PipelineThemeSwitch v-if="themed && !isMdUp" />
        <span v-if="updatedLabel && isMdUp" class="pl-updated" data-testid="pipeline-updated" data-pl-part="meta-label">{{ updatedLabel }}</span>
        <!-- The tabs are siblings of this header, so a tab's create action
             teleports in here. Below 768px the same slot is the floating
             create button. -->
        <div id="pipeline-actions" class="pl-actions" />
      </div>

      <div class="pl-tabs-row">
      <nav class="pl-tabs" :aria-label="t('pipeline.pipeline_view.tabs_aria')" data-testid="pipeline-tabs" data-pl-part="tabs">
        <router-link
          v-for="tab in shownTabs"
          :key="tab.path"
          :to="tabTo(tab)"
          class="pl-tab focus-visible:outline-2 focus-visible:outline-blue-500"
          :class="{ 'is-active': isActive(tab) }"
          :aria-current="isActive(tab) ? 'page' : undefined"
          :data-testid="`pipeline-tab-${tab.key}`"
          data-pl-part="tab"
        >
          {{ tab.labelKey ? t(tab.labelKey) : tab.label }}
          <span
            v-if="tabCount(tab) != null"
            class="pl-tab__count"
            :data-testid="`pipeline-count-${tab.key}`"
            data-pl-part="count"
          >{{ tabCount(tab) }}</span>
        </router-link>
      </nav>
      <PipelineThemeSwitch v-if="themed && isMdUp" />
      </div>
    </header>

    <!-- A count nobody could fetch costs the header its numbers, never the
         page its rows. -->
    <p v-if="countsError" class="pl-counts-error" role="status" data-testid="pipeline-counts-error">
      {{ t('pipeline.pipeline_view.counts_unavailable', { error: countsError }) }}
    </p>

    <!-- Kept alive rather than keyed by path, so a tab keeps its filters,
         selection and scroll across a switch. `include` rather than a `v-if`
         on the child: a KeepAlive whose single slot is conditionally empty
         corrupts Vue's activate/deactivate bookkeeping. -->
    <!-- Hidden, not unmounted, while a theme module loads: a theme never
         flashes in over classic, and the kept-alive tabs keep their state. -->
    <div v-show="themeReady || !themed" class="pl-body">
      <router-view v-slot="{ Component }">
        <KeepAlive :include="CACHED_TABS">
          <component :is="Component" :key="route.path" />
        </KeepAlive>
      </router-view>
    </div>

    <template v-if="canWrite && creating">
      <TaskComposerDialog
        :key="'task-' + opening" composer :seed="seeds.task" @switch-kind="switchCreate"
        v-model:open="taskOpen"
        :projects="projects"
        :project="createProject"
        :feature="prefill?.feature || prefill?.follows"
        @created="taskCreated"
      />
      <NewFeatureDialog :key="'feature-' + opening" composer :seed="seeds.feature" @switch-kind="switchCreate" v-model:open="featureOpen" :scope="createProject" :follows="prefill?.follows" @declared="featureDeclared" />
      <NewDefectDialog :key="'defect-' + opening" composer :seed="seeds.defect" @switch-kind="switchCreate" v-model:open="defectOpen" :feature="prefill?.feature || prefill?.follows" @created="defectCreated" />
    </template>
  </div>
</template>

<style scoped>
.pl-shell { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.pl-head { border-bottom: 1px solid var(--color-border); }
.pl-head__row {
    display: flex; align-items: center; gap: 0.75rem; flex-wrap: nowrap;
    min-width: 0; padding-bottom: 0.6rem;
    /* Fixed, so a tab's teleported create button never changes the header's
       height — a shift there moves the scroller's anchored offset. */
    min-height: 3rem;
}
.pl-head__title { display: flex; align-items: center; gap: 0.75rem; min-width: 0; }
.pl-head__title .page-title { margin: 0; white-space: nowrap; }
.pl-subline {
    min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    font-size: 12.5px; color: var(--color-fg-muted);
}
.pl-spacer { flex: 1 1 auto; }
.pl-updated { font-size: 12px; color: var(--color-fg-faint); white-space: nowrap; }
.pl-actions { display: flex; align-items: center; gap: 0.5rem; flex: none; }

.pl-tabs-row { display: flex; align-items: center; gap: 0.75rem; }
.pl-tabs-row :deep(.pl-theme-switch) { margin-left: auto; }
.pl-head :deep(.pl-theme-switch) { height: 28px; padding: 0 0.5rem; font-size: 12px; color: var(--color-fg-muted); }
.pl-body { display: contents; }
.pl-tabs { display: flex; gap: 1.25rem; margin-bottom: -1px; }
.pl-tab {
    display: inline-flex; align-items: center; gap: 0.4rem;
    padding: 0.5rem 0.1rem; font-size: 13.5px; font-weight: 500;
    color: var(--color-fg-muted); text-decoration: none;
    border-bottom: 2px solid transparent;
}
.pl-tab:hover { color: var(--color-fg); }
.pl-tab.is-active { color: var(--color-primary); border-bottom-color: var(--color-primary); }
.pl-tab__count {
    border-radius: var(--radius-md); background: var(--color-surface-3);
    padding: 0 0.35rem; font-size: 11px; color: var(--color-fg-muted);
    font-variant-numeric: tabular-nums;
}
.pl-counts-error { font-size: 0.8125rem; color: var(--color-fg-muted); }

@media (max-width: 767.98px) {
    .pl-head { border-bottom: 0; }
    .pl-head__title { flex-direction: column; align-items: flex-start; gap: 0; }
    .pl-tabs-row > .pl-tabs { flex: 1; }
    .pl-tabs {
        gap: 0; margin: 0; padding: 3px; border-radius: var(--radius-xl);
        background: var(--color-surface-3);
    }
    .pl-tab {
        flex: 1; justify-content: center; min-height: 44px;
        border-bottom: 0; border-radius: var(--radius-lg); color: var(--color-fg-muted);
    }
    .pl-tab.is-active {
        background: var(--color-surface); color: var(--color-fg);
        box-shadow: 0 1px 2px rgb(0 0 0 / 0.08);
    }
    .pl-tab__count { display: none; }
    /* The create action floats bottom-right as a round "+" on a phone. */
    .pl-actions {
        /* Above the app's own quick-capture bubble, which owns the corner. */
        position: fixed; right: 1rem; bottom: calc(5rem + env(safe-area-inset-bottom));
        z-index: 30;
    }
    .pl-actions :deep(button) {
        width: 56px; height: 56px; border-radius: 999px; padding: 0;
        font-size: 0; gap: 0;
    }
    .pl-actions :deep(button.pcb-more) {
        width: 40px; height: 40px; align-self: center; margin-right: 0.5rem;
        border-radius: 999px;
    }
    .pl-actions :deep(.pcb) { flex-direction: row-reverse; }
    .pl-actions :deep(button.pcb-main) { border-radius: 999px; }
    .pl-actions :deep(button kbd), .pl-actions :deep(button span) { display: none; }
    .pl-actions :deep(button svg) { width: 20px; height: 20px; }
}
</style>

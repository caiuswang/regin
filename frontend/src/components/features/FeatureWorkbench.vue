<script setup>
// The workbench: where a feature is worked.
//
// Sections in the order the work runs — PLAN (spec, slices, images), BUILD
// (tasks, branch), CHECK (defects, sessions), CONTEXT (related) — laid out on
// one page, with a grouped index beside them (a chip strip on a phone). Tasks
// and defects are what an operator comes here for, so they open unfolded;
// every other section folds to its heading and a one-line summary.
//
// A hash lands on its section: the section unfolds first, then scrolls to
// the top under the sticky strip. That is how every `#feature-…` link — the
// index, a `next_step`, the overview's facts — reaches its rows.
import { computed, nextTick, onBeforeUnmount, onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import FeatureBranch from './FeatureBranch.vue'
import FeatureDefects from './FeatureDefects.vue'
import FeatureGraphPreview from './FeatureGraphPreview.vue'
import FeatureImages from './FeatureImages.vue'
import FeatureRelated from './FeatureRelated.vue'
import FeatureSessions from './FeatureSessions.vue'
import FeatureSlices from './FeatureSlices.vue'
import FeatureSpec from './FeatureSpec.vue'
import FeatureStageLine from './FeatureStageLine.vue'
import FeatureTasks from './FeatureTasks.vue'
import WorkbenchSection from './WorkbenchSection.vue'
import {
  DEFECTS_ANCHOR, GRAPH_ANCHOR, IMAGES_ANCHOR, RELATED_ANCHOR, SESSIONS_ANCHOR, SLICES_ANCHOR,
  SPEC_ANCHOR, TASKS_ANCHOR,
} from '../../utils/featureLinks'
import { asOf } from '../../utils/ledgerFormat'
import { wordCount } from './specParts.js'
import { useArrivalHash, useLedger } from './ledgerContext.js'
import { useWorkbenchSlot } from '../../composables/useWorkbenchLayout.js'
import { arrangeGroups, coreKey } from '../../workbench/core.js'
import { extensionTitle, isCoreId } from '../../workbench/runtime.js'
import ExtensionSurface from '../workbench/ExtensionSurface.vue'

const {
  ledger, canWrite, canOpenTrace, editorFocus, images, attachToSpec, detachFromSpec,
  setLedger, onReload, reread, onSlicesChanged, create,
} = useLedger()
const { t } = useI18n()
const router = useRouter()
const l = computed(() => ledger.value)

const BRANCH_ANCHOR = 'feature-branch'
// Which section each address lands in. The graph lives inside Tasks.
const SECTION_OF = {
  [SPEC_ANCHOR]: 'spec', [SLICES_ANCHOR]: 'slices', [IMAGES_ANCHOR]: 'images',
  [TASKS_ANCHOR]: 'tasks', [GRAPH_ANCHOR]: 'tasks', [BRANCH_ANCHOR]: 'branch',
  [DEFECTS_ANCHOR]: 'defects', [SESSIONS_ANCHOR]: 'sessions', [RELATED_ANCHOR]: 'related',
}
const ANCHOR_OF = {
  spec: SPEC_ANCHOR, slices: SLICES_ANCHOR, images: IMAGES_ANCHOR, tasks: TASKS_ANCHOR,
  branch: BRANCH_ANCHOR, defects: DEFECTS_ANCHOR, sessions: SESSIONS_ANCHOR, related: RELATED_ANCHOR,
}

// The sections are the `feature.section` slot: the project's layout orders,
// hides and pre-opens them. A section the reader (or a landing) already
// toggled keeps its state when the layout arrives.
const slot = useWorkbenchSlot('feature.section', () => l.value.project_id)
// A core section is keyed by its core key, an extension's by its full id.
const sectionKeys = computed(() => slot.order.value
  .filter(id => !isCoreId(id) || coreKey(id) in ANCHOR_OF)
  .map(id => (isCoreId(id) ? coreKey(id) : id)))
const isExtension = key => !(key in ANCHOR_OF)
const isOpen = key => (key in open ? open[key] : slot.open.value.has(key))
const titleOf = key => (isExtension(key) ? extensionTitle(key) : sectionTitle(key))
const open = reactive(Object.fromEntries(Object.keys(ANCHOR_OF)
  .map(key => [key, slot.open.value.has(`core.${key}`)])))
const toggled = new Set()
watch(slot.open, (ids) => {
  for (const key of Object.keys(open)) if (!toggled.has(key)) open[key] = ids.has(`core.${key}`)
})
function setOpen(key, value) {
  open[key] = value
  toggled.add(key)
}

const showGraph = ref(false)

const tasksCard = ref(null)
const graphPreview = ref(null)
const defectsCard = ref(null)
const taskCount = ref(null)
const sliceCount = ref(null)
const branchCount = ref(null)

onBeforeUnmount(onReload(() => Promise.all([
  tasksCard.value?.load(), graphPreview.value?.reload(), defectsCard.value?.load(),
])))

// The section a landing is holding on screen. On an arrival the open
// sections above it (tasks, branch, defects) are still reading their lists,
// so it would be pushed down as they render: every resize of the sections
// re-aligns it, until the reader's own input takes the page back.
let holding = ''
const sectionsEl = ref(null)
const align = () => document.getElementById(`wb-section-${holding}`)
  ?.scrollIntoView({ block: 'start' })

function land(anchor) {
  const key = SECTION_OF[anchor]
  if (!key) return
  setOpen(key, true)
  if (anchor === GRAPH_ANCHOR) showGraph.value = true
  holding = key
  nextTick(align)
}

const RELEASE_ON = ['wheel', 'touchstart', 'keydown', 'pointerdown']
const release = () => { holding = '' }
let resized = null
let pane = null
onMounted(() => {
  resized = new ResizeObserver(() => { if (holding) align() })
  resized.observe(sectionsEl.value)
  pane = sectionsEl.value.closest('.content-scroll')
  for (const kind of RELEASE_ON) pane?.addEventListener(kind, release, { passive: true })
})
onBeforeUnmount(() => {
  resized?.disconnect()
  for (const kind of RELEASE_ON) pane?.removeEventListener(kind, release)
})
useArrivalHash(ledger, Object.keys(SECTION_OF), land)

// Replace, not push: an in-page jump is not a place Back returns to.
function jump(key) {
  land(ANCHOR_OF[key])
  router.replace({ hash: `#${ANCHOR_OF[key]}` })
}

const relatedCount = computed(() => ['follows', 'followed_by', 'related']
  .reduce((sum, key) => sum + (l.value.links?.[key]?.length || 0), 0))

const tr = (key, args, n) => (n === undefined
  ? t(`pipeline.feature_ledger_view.workbench.${key}`, args)
  : t(`pipeline.feature_ledger_view.workbench.${key}`, args, n))
const sectionTitle = (key) => t(`pipeline.feature_ledger_view.section.${key}`)

const specSummary = computed(() => {
  const x = l.value
  if (!(x.body || '').trim()) return tr('summary.spec_empty')
  const parts = [tr('summary.words', { n: wordCount(x.body) })]
  if (x.external_ref) {
    parts.push(x.synced_at
      ? tr('summary.from_synced', { ref: x.external_ref, time: asOf(x.synced_at) })
      : tr('summary.from', { ref: x.external_ref }))
  }
  return parts.join(' · ')
})

const sliceSummary = computed(() => {
  const c = sliceCount.value
  if (!c) return ''
  if (!c.total) return tr('summary.slices_none')
  const parts = [tr('summary.slices', { n: c.total }, c.total)]
  if (c.scenarios) parts.push(tr('summary.scenarios', { covered: c.covered, total: c.scenarios }))
  if (c.total - c.transcribed) parts.push(tr('summary.untranscribed', { n: c.total - c.transcribed }))
  return parts.join(' · ')
})

const taskSummary = computed(() => {
  const c = taskCount.value
  if (!c) return ''
  return c.total ? tr('summary.tasks', { done: c.done, total: c.total }) : tr('summary.tasks_none')
})

const defectSummary = computed(() => {
  const d = l.value.defects
  if (!d.total) return tr('summary.defects_none')
  return [tr('summary.defects_open', { n: d.open, total: d.total }),
    d.escapes ? tr('summary.defects_escaped', { n: d.escapes }) : ''].filter(Boolean).join(' · ')
})

const sessionSummary = computed(() => {
  const n = l.value.sessions.rows.length
  return n ? tr('summary.sessions', { n }) : tr('summary.sessions_none')
})

const relatedSummary = computed(() => {
  const n = relatedCount.value
  const back = (l.value.referenced_by || []).length
  if (!n && !back) return tr('summary.related_none')
  return [n ? tr('summary.links', { n }, n) : '', back ? tr('summary.backlinks', { n: back }, back) : '']
    .filter(Boolean).join(' · ')
})

const branchSummary = computed(() => {
  const c = branchCount.value
  if (!c) return ''
  if (c.error) return t('misc.feature_branch.git_unreadable', { error: c.error })
  return [c.name || t('misc.feature_branch.none'),
    t('misc.feature_branch.run_branches', { n: c.runs }, c.runs)].join(' · ')
})

const imageSummary = computed(() => {
  const n = images.items.value.length
  return n ? tr('summary.images', { n }) : tr('summary.images_none')
})

// Every count is the one its section draws, off the list that section reads.
const coreGroups = computed(() => {
  const x = l.value
  const tc = taskCount.value
  const sc = sliceCount.value
  const bc = branchCount.value
  return [
    { key: 'plan', links: [
      { key: 'spec' },
      { key: 'slices', count: sc && sc.total ? `${sc.transcribed}/${sc.total}` : null },
      { key: 'images', count: String(images.items.value.length) },
    ] },
    { key: 'build', links: [
      { key: 'tasks', count: tc ? `${tc.done}/${tc.total}` : null },
      { key: 'branch', count: bc && bc.runs ? `${bc.unmerged}/${bc.runs}` : null },
    ] },
    { key: 'check', links: [
      { key: 'defects', count: `${x.defects.open}/${x.defects.total}`, alarm: x.defects.open > 0 },
      { key: 'sessions', count: String(x.sessions.rows.length) },
    ] },
    { key: 'context', links: [
      { key: 'related', count: relatedCount.value ? String(relatedCount.value) : null },
    ] },
  ]
})
const summaries = computed(() => ({
  spec: specSummary.value, slices: sliceSummary.value, images: imageSummary.value,
  tasks: taskSummary.value, branch: branchSummary.value, defects: defectSummary.value,
  sessions: sessionSummary.value, related: relatedSummary.value,
}))
// The index lists the sections the slot renders, in its order.
const groups = computed(() => arrangeGroups(
  coreGroups.value.map(g => ({ ...g, links: g.links.map(item => ({ ...item, id: `core.${item.key}` })) })),
  slot.order.value))
</script>

<template>
  <div :class="['wb', { 'is-editor-focus': editorFocus }]" data-testid="feature-workbench">
    <FeatureStageLine />

    <div class="wb-grid">
      <nav class="wb-nav" :aria-label="tr('nav_aria')" data-testid="workbench-nav" data-pl-part="wb-nav">
        <div v-for="g in groups" :key="g.key" class="wb-group" data-pl-part="wb-group">
          <span class="wb-group-label" data-pl-part="wb-group-label">
            <PlGlyph :kind="`wb.${g.key}`" />{{ tr(`group.${g.key}`) }}
          </span>
          <a
            v-for="item in g.links" :key="item.key"
            :href="`#${ANCHOR_OF[item.key]}`"
            class="wb-link focus-visible:outline-2 focus-visible:outline-blue-500"
            :data-testid="`wb-nav-${item.key}`"
            data-pl-part="wb-link"
            @click.prevent="jump(item.key)"
          >
            <span>{{ sectionTitle(item.key) }}</span>
            <span
              v-if="item.count" :class="['wb-count', { 'is-alarm': item.alarm }]"
              data-pl-part="wb-count" :data-tone="item.alarm ? 'alarm' : undefined"
            >{{ item.count }}</span>
          </a>
        </div>
      </nav>

      <div ref="sectionsEl" class="wb-sections" data-pl-part="wb-sections">
        <WorkbenchSection
          v-for="key in sectionKeys" :key="key"
          :open="isOpen(key)" :section-key="key" :title="titleOf(key)" :summary="summaries[key]"
          @update:open="setOpen(key, $event)"
        >
          <template v-if="key === 'spec'" #aside><div id="wb-spec-actions" /></template>
          <template v-else-if="key === 'tasks'" #aside>
            <div id="wb-tasks-actions" class="wb-aside-slot" />
            <Button
              v-if="taskCount?.total"
              variant="ghost" size="sm" data-testid="tasks-show-graph"
              :aria-pressed="showGraph" :aria-label="showGraph ? tr('hide_graph') : tr('show_graph')"
              @click="showGraph = !showGraph"
            >
              <Icon name="dependency-tree" :size="12" />
              {{ showGraph ? tr('hide_graph') : tr('show_graph') }}
            </Button>
          </template>
          <template v-else-if="key === 'defects'" #aside><div id="wb-defects-actions" class="wb-aside-slot" /></template>

          <FeatureSpec
            v-if="key === 'spec'"
            actions-target="#wb-spec-actions"
            :feature-id="l.id"
            :body="l.body"
            :images="images.items.value"
            :can-write="canWrite"
            :attach="attachToSpec"
            :detach="detachFromSpec"
            :tracked="!l.stage_live"
            :tracker="l.origin"
            :external-url="l.external_url"
            :project="l.project_id"
            :title="l.title"
            @saved="setLedger"
          />
          <FeatureSlices
            v-else-if="key === 'slices'"
            :feature-id="l.id"
            :body="l.body || ''"
            :can-write="canWrite"
            :project-id="l.project_id"
            @changed="onSlicesChanged"
            @counted="sliceCount = $event"
          />
          <FeatureImages
            v-else-if="key === 'images'"
            :items="images.items.value"
            :busy="images.busy.value"
            :error="images.error.value"
            :can-write="canWrite"
            @pick="images.add"
            @remove="images.remove"
          />
          <template v-else-if="key === 'tasks'">
            <FeatureGraphPreview
              v-if="showGraph && taskCount?.total" :ref="el => { graphPreview = el }" class="wb-graph" :feature-id="l.id"
              :can-write="canWrite" @changed="reread"
            />
            <FeatureTasks
              :ref="el => { tasksCard = el }" actions-target="#wb-tasks-actions"
              :feature-id="l.id" :can-write="canWrite"
              :has-slices="l.slice_tasks > 0"
              :project-id="l.project_id"
              :sessions="l.sessions.rows"
              :can-open-trace="canOpenTrace"
              @counted="taskCount = $event"
              @new-task="create('task')"
              @changed="reread"
            />
          </template>
          <FeatureBranch
            v-else-if="key === 'branch'"
            :feature-id="l.id" :branch="l.branch || null" :can-write="canWrite"
            @saved="setLedger"
            @counted="branchCount = $event"
          />
          <FeatureDefects
            v-else-if="key === 'defects'"
            :ref="el => { defectsCard = el }" actions-target="#wb-defects-actions" :feature="l" :can-write="canWrite"
            @changed="reread" @report="create('defect')"
          />
          <FeatureSessions v-else-if="key === 'sessions'" />
          <FeatureRelated
            v-else-if="key === 'related'"
            :feature-id="l.id"
            :links="l.links || {}"
            :referenced-by="l.referenced_by || []"
            :can-write="canWrite"
            @changed="reread"
          />
          <ExtensionSurface v-else-if="isExtension(key)" :id="key" :project="l.project_id" :feature="l" />
        </WorkbenchSection>
      </div>
    </div>
  </div>
</template>

<style scoped>
.wb { display: flex; flex-direction: column; gap: 1rem; margin-top: 0.75rem; }
.wb-grid {
    display: grid; gap: 1.5rem; align-items: start;
    grid-template-columns: 11rem minmax(0, 1fr);
}
.wb-nav {
    position: sticky; top: 0; z-index: 10;
    display: flex; flex-direction: column; gap: 0.85rem;
}
.wb-group { display: flex; flex-direction: column; gap: 0.1rem; }
.wb-group-label {
    padding: 0 0.625rem 0.25rem;
    font-family: var(--font-mono); font-size: 10.5px; font-weight: 500;
    letter-spacing: 0.08em; text-transform: uppercase;
    color: var(--color-fg-subtle);
}
.wb-link {
    display: flex; justify-content: space-between; gap: 0.5rem;
    align-items: center; min-height: 2.25rem; padding: 0 0.625rem; border-radius: 4px;
    font-size: 0.8125rem; font-weight: 500; color: var(--color-fg-muted); text-decoration: none;
}
.wb-link:hover { color: var(--color-fg); background: var(--color-surface-2); }
.wb-nav { gap: 0.5rem; }
.wb-count { font-size: 11.5px; color: var(--color-fg-subtle); font-variant-numeric: tabular-nums; }
.wb-count.is-alarm { color: var(--color-danger); font-weight: 600; }
.wb-sections { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.wb-graph { margin-bottom: 0.75rem; }
.wb-aside-slot { display: contents; }
/* A phone or a narrow pane: the index becomes a sticky strip of chips. The
   strip pins at the scroll pane's own padding, as the overview's does. */
@media (max-width: 1023px) {
    .wb-grid { grid-template-columns: minmax(0, 1fr); gap: 0.75rem; }
    .wb-nav {
        top: -1.5rem; flex-direction: row; gap: 0.25rem; align-items: center;
        overflow-x: auto; white-space: nowrap; scrollbar-width: none;
        padding: 0.35rem 0; background: var(--color-surface);
        border-bottom: 1px solid var(--color-border);
    }
    .wb-nav::-webkit-scrollbar { display: none; }
    .wb-group { flex-direction: row; align-items: center; gap: 0.1rem; flex: none; }
    .wb-group-label { padding: 0 0.25rem 0 0.5rem; }
}
@media (max-width: 767px) {
    .wb-nav { top: -1rem; }
}

/* The spec editor's focus layout: the page is the spec, nothing else. */
.wb.is-editor-focus > :not(.wb-grid),
.wb.is-editor-focus .wb-nav,
.wb.is-editor-focus .wb-sections > :not(:has(.md-editor.is-focus)) { display: none; }
.wb.is-editor-focus .wb-grid { grid-template-columns: minmax(0, 1fr); }
</style>

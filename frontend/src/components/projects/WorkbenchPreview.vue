<script setup>
import { computed, markRaw, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import ExtensionSurface from '../workbench/ExtensionSurface.vue'
import FeaturesInFlightPanel from '../pipeline/FeaturesInFlightPanel.vue'
import NeedsDecisionPanel from '../pipeline/NeedsDecisionPanel.vue'
import RunNextPanel from '../pipeline/RunNextPanel.vue'
import LooseTasksPanel from '../pipeline/LooseTasksPanel.vue'
import { coreKey } from '../../workbench/core.js'
import { extensionTitle, loadExtensionTheme } from '../../workbench/runtime.js'
import { THEMES, classicTheme } from '../../pipeline/themes/registry.js'

const props = defineProps({
  rows: { type: Object, required: true },
  projectId: { type: [Number, String], default: null },
  theme: { type: String, default: 'pixel' },
  dirty: { type: Boolean, default: false },
})
const { t } = useI18n()
const frame = ref(null)
const target = ref(null)
const view = ref('overview.panel')
const data = ref(null)
const error = ref('')
const themeModule = ref(markRaw(classicTheme))
const visible = slot => (props.rows[slot] || []).filter(row => !row.hidden)
const label = id => coreKey(id) ? t(`pipeline.workbench_editor.contrib.${coreKey(id).replace(/-/g, '_')}`) : extensionTitle(id)
const selectedRows = computed(() => visible(view.value))
const views = [
  { id: 'overview.panel', title: 'Overview' },
  { id: 'feature.section', title: 'Feature sections' },
  { id: 'page', title: 'Extension pages' },
]
const scope = computed(() => props.projectId == null ? {} : { project: String(props.projectId) })
const featuresTo = () => ({ path: '/features', query: scope.value })
const tasksTo = computed(() => ({ path: '/tasks', query: scope.value }))
const parts = computed(() => Object.fromEntries((data.value?.loop.stages.find(s => s.label === 'Features')?.parts || []).map(p => [p.key, p.n])))

function panel(id) {
  const d = data.value
  if (!d) return null
  const slots = { ...classicTheme.slots, ...themeModule.value.slots }
  const panels = {
    'core.loop': [slots.OverviewLoop, { loop: d.loop, ready: d.run_next.ready, compact: true, scope: scope.value }],
    'core.project-scope': d.project_head && [slots.ProjectScopePanel, { head: d.project_head, featuresTo: featuresTo(), manageTo: `/projects/${props.projectId}` }],
    'core.features-in-flight': [FeaturesInFlightPanel, { flight: d.features_in_flight, parts: parts.value, featuresTo }],
    'core.needs-decision': [NeedsDecisionPanel, { decision: d.needs_decision, compact: true, featuresTo }],
    'core.run-next': [RunNextPanel, { runNext: d.run_next, running: d.running, recentlyDone: d.recently_done, compact: true, tasksTo: tasksTo.value }],
    'core.loose-tasks': d.loose_tasks?.total && [LooseTasksPanel, { loose: d.loose_tasks, tasksTo: tasksTo.value }],
    'core.projects': d.projects && [slots.ProjectsPanel, { panel: d.projects, compact: true }],
  }
  const entry = panels[id]
  return entry ? { component: entry[0], props: entry[1] } : null
}

let issued = 0
watch(() => props.projectId, async project => {
  const mine = ++issued
  data.value = null
  error.value = ''
  try {
    const body = await api.get(`/pipeline/overview${project == null ? '' : `?project=${encodeURIComponent(project)}`}`)
    if (mine === issued) data.value = body
  } catch (e) {
    if (mine === issued) error.value = e?.message || String(e)
  }
}, { immediate: true })

function copyStyles() {
  const doc = frame.value?.contentDocument
  if (!doc || !target.value) return
  doc.head.querySelectorAll('[data-preview-style]').forEach(el => el.remove())
  document.head.querySelectorAll('style, link[rel="stylesheet"]').forEach(el => {
    const clone = el.cloneNode(true)
    clone.setAttribute('data-preview-style', '')
    doc.head.appendChild(clone)
    if (clone.dataset.extTheme) clone.disabled = clone.dataset.extTheme !== props.theme
  })
  doc.documentElement.setAttribute('data-pl-theme', props.theme)
  doc.documentElement.setAttribute('data-theme', document.documentElement.getAttribute('data-theme') || 'light')
}
let stylesObserver
let themeObserver
function ready() {
  const doc = frame.value.contentDocument
  target.value = doc.body
  doc.body.style.cssText = 'margin:0;padding:12px;min-width:0;background:var(--color-bg);color:var(--color-fg);'
  copyStyles()
  stylesObserver?.disconnect()
  themeObserver?.disconnect()
  stylesObserver = new MutationObserver(copyStyles)
  stylesObserver.observe(document.head, { childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ['disabled'] })
  themeObserver = new MutationObserver(copyStyles)
  themeObserver.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
}
let themeIssued = 0
watch(() => [props.theme, props.projectId], async ([id, project]) => {
  const mine = ++themeIssued
  try {
    const loaded = THEMES[id] ? await THEMES[id].load() : (await loadExtensionTheme(id, project), classicTheme)
    if (mine !== themeIssued) return
    themeModule.value = markRaw(loaded)
  } catch {
    if (mine === themeIssued) themeModule.value = markRaw(classicTheme)
  }
  copyStyles()
}, { immediate: true })
onBeforeUnmount(() => { stylesObserver?.disconnect(); themeObserver?.disconnect() })
</script>

<template>
  <section class="wb-preview pl-panel" data-testid="wb-preview" aria-labelledby="wb-preview-title">
    <header class="pl-panel__head preview-head">
      <h3 id="wb-preview-title" class="pl-panel__title">Live preview</h3>
      <span role="status" class="preview-status">{{ dirty ? 'Unsaved changes' : 'Saved layout' }}</span>
    </header>
    <p class="preview-note">Real project data. Core panels are read-only here. Changes to layout stay in this draft until you save.</p>
    <div class="preview-views" role="group" aria-label="Preview surface">
      <Button v-for="item in views" :key="item.id" size="sm" :variant="view === item.id ? 'secondary' : 'ghost'" :aria-pressed="view === item.id" @click="view = item.id">{{ item.title }}</Button>
      <span class="preview-status">Theme: {{ theme }}</span>
    </div>
    <p v-if="error" role="alert" class="preview-note">{{ error }}</p>
    <iframe ref="frame" title="Workbench live preview" data-testid="wb-preview-frame" class="preview-frame" srcdoc="<!doctype html><html><head></head><body></body></html>" @load="ready" />
    <Teleport v-if="target" :to="target">
      <div class="preview-content">
        <details class="preview-nav">
          <summary>Navigation · {{ visible('nav').length }} items</summary>
          <ul><li v-for="row in visible('nav')" :key="row.id" :data-preview-id="row.id">{{ label(row.id) }}</li></ul>
        </details>
        <div class="preview-tabs" aria-label="Pipeline tabs">
          <span v-for="row in visible('pipeline.tab')" :key="row.id" :data-preview-id="row.id">{{ label(row.id) }}</span>
        </div>
        <p v-if="view === 'feature.section'" class="preview-note">Section structure and default fold state. Open a feature to see its content.</p>
        <p v-if="view === 'overview.panel' && !data && !error" class="preview-note">Loading project data…</p>
        <p v-if="!selectedRows.length" class="preview-note">No visible components in this area. Add one from the component library or turn on an existing component.</p>
        <div class="preview-panels">
          <template v-for="row in selectedRows" :key="`${view}-${row.id}`">
            <details v-if="view === 'feature.section'" class="preview-section" :open="row.open" :data-preview-id="row.id">
              <summary>{{ label(row.id) }}</summary>
              <ExtensionSurface v-if="!coreKey(row.id)" :id="row.id" :project="projectId" />
              <p v-else class="preview-note">Feature content</p>
            </details>
            <ExtensionSurface v-else-if="!coreKey(row.id)" :id="row.id" :project="projectId" :data-preview-id="row.id" />
            <div v-else-if="view === 'overview.panel' && panel(row.id)" inert :data-preview-id="row.id">
              <component :is="panel(row.id).component" v-bind="panel(row.id).props" />
            </div>
          </template>
        </div>
      </div>
    </Teleport>
  </section>
</template>

<style scoped>
.wb-preview { position: sticky; top: 1rem; min-width: 0; overflow: hidden; }
.preview-head { flex-wrap: wrap; gap: 0.5rem; }
.preview-status { color: var(--color-fg-muted); font-size: 12px; }
.preview-note { margin: 0; padding: 0.75rem 1rem; color: var(--color-fg-muted); font-size: 12.5px; line-height: 1.6; }
.preview-views { display: flex; align-items: center; flex-wrap: wrap; gap: 0.4rem; padding: 0 1rem 0.75rem; }
.preview-frame { display: block; width: 100%; height: 650px; border: 0; border-top: 1px solid var(--color-border); background: var(--color-bg); }
.preview-content, .preview-panels { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.preview-nav, .preview-section { border: 1px solid var(--color-border); border-radius: var(--radius-sm); padding: 0.75rem; font-size: 13px; }
.preview-nav summary, .preview-section summary { cursor: pointer; }
.preview-nav summary:focus-visible, .preview-section summary:focus-visible { outline: 2px solid var(--color-accent); outline-offset: 2px; }
.preview-nav li { padding: 0.3rem; }
.preview-tabs { display: flex; flex-wrap: wrap; gap: 0.75rem; padding: 0.6rem; border-bottom: 1px solid var(--color-border); font-size: 13px; }
@media (max-width: 1200px) { .wb-preview { position: static; } }
</style>

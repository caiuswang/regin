<script setup>
// The Workbench tab of a project's page: which surfaces each slot shows, in
// what order, which feature sections open by default, and the project's
// default pipeline theme. `projectId` null edits the global layout every
// project without its own row falls back to.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import ExtensionTemplatePicker from './ExtensionTemplatePicker.vue'
import WorkbenchSlotList from './WorkbenchSlotList.vue'
import WorkbenchPreview from './WorkbenchPreview.vue'
import WorkbenchComponentLibrary from './WorkbenchComponentLibrary.vue'
import { useConfirm } from '../../composables/useConfirm'
import { useFlash } from '../../composables/useFlash'
import { reloadWorkbenchLayout } from '../../composables/useWorkbenchLayout.js'
import { choiceLabel, themeChoices } from '../../composables/usePipelineTheme'
import { loadExtensions, useExtensionLoader } from '../../workbench/runtime.js'
import { EDITABLE_SLOTS, buildLayout, slotRows } from '../../workbench/editor.js'

const props = defineProps({
  projectId: { type: [String, Number, null], default: null },
})
const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()

const isAdmin = computed(() => api.getStoredUser()?.role === 'admin')
const isGlobal = computed(() => props.projectId == null)
const scopeId = computed(() => (isGlobal.value ? null : Number(props.projectId)))
useExtensionLoader(scopeId)
const path = () => `/workbench/layout${isGlobal.value ? '' : `?project=${encodeURIComponent(props.projectId)}`}`

const doc = ref(null)
const error = ref('')
const busy = ref(false)
const edits = ref({})
const theme = ref('')
const extensions = ref([])
const inheritedTheme = ref('pixel')

const savedRows = slot => slotRows(slot, doc.value?.layout?.slots?.[slot],
  doc.value?.effective?.slots?.[slot], { admin: isAdmin.value, extensions: extensions.value })
const rowsOf = slot => edits.value[slot] || savedRows(slot)
const previewRows = computed(() => Object.fromEntries(EDITABLE_SLOTS.map(slot => [slot, rowsOf(slot)])))
const previewTheme = computed(() => theme.value || inheritedTheme.value)

// An edit undone by hand is no edit: saving it would pin an inheriting slot.
function edit(slot, rows) {
  const { [slot]: _, ...rest } = edits.value
  edits.value = JSON.stringify(rows) === JSON.stringify(savedRows(slot)) ? rest : { ...rest, [slot]: rows }
}
const customized = slot => slot in edits.value || !!doc.value?.layout?.slots?.[slot]
const storedTheme = computed(() => doc.value?.layout?.theme || '')
const dirty = computed(() => Object.keys(edits.value).length > 0 || theme.value !== storedTheme.value)

// A stored theme the project no longer offers still shows as what is saved.
const themeOptions = computed(() => {
  const offered = themeChoices(scopeId.value).map(entry => ({ value: entry.id, label: choiceLabel(t, entry) }))
  const missing = storedTheme.value && !offered.some(o => o.value === storedTheme.value)
  return [
    { value: '', label: isGlobal.value ? t('pipeline.workbench_editor.theme_default') : t('pipeline.workbench_editor.theme_inherit') },
    ...offered,
    ...(missing ? [{ value: storedTheme.value, label: storedTheme.value }] : []),
  ]
})

function adopt(body) {
  doc.value = body
  edits.value = {}
  theme.value = body?.layout?.theme || ''
}

let loadIssued = 0
async function load() {
  const mine = ++loadIssued
  error.value = ''
  const requestedPath = path()
  const suffix = isGlobal.value ? '' : `?project=${encodeURIComponent(props.projectId)}`
  try {
    const [body, listing, global] = await Promise.all([
      api.get(requestedPath), api.get(`/extensions${suffix}`),
      isGlobal.value ? Promise.resolve(null) : api.get('/workbench/layout'),
    ])
    if (mine !== loadIssued) return
    extensions.value = listing.extensions || []
    inheritedTheme.value = global?.effective?.theme || 'pixel'
    adopt(body)
  } catch (e) {
    if (mine === loadIssued) error.value = e?.message || String(e)
  }
}
watch(() => props.projectId, load, { immediate: true })

async function componentsChanged() {
  await loadExtensions(scopeId.value)
  await load()
  reloadWorkbenchLayout(scopeId.value)
}

async function run(request, doneKey) {
  busy.value = true
  try {
    const res = await request()
    if (res?.ok === false) {
      // A 409 means someone saved since this page read: show what is stored now.
      flash(res.status === 409 ? t('pipeline.workbench_editor.conflict') : res.msg, 'error')
      if (res.status === 409) await load()
      return
    }
    adopt(res)
    reloadWorkbenchLayout(isGlobal.value ? null : Number(props.projectId))
    flash(t(doneKey), 'success')
  } finally {
    busy.value = false
  }
}

function save() {
  const layout = buildLayout(doc.value?.layout, edits.value, theme.value)
  const body = { layout }
  if (doc.value?.version != null) body.version = doc.value.version
  return run(() => api.put(path(), body), 'pipeline.workbench_editor.saved')
}

async function presetApplied() {
  await load()
  reloadWorkbenchLayout(scopeId.value)
}

async function reset() {
  const key = isGlobal.value ? 'reset_global' : 'reset_project'
  const ok = await confirm(t(`pipeline.workbench_editor.${key}`), t(`pipeline.workbench_editor.${key}_body`), true)
  if (ok) await run(() => api.del(path()), 'pipeline.workbench_editor.reset_done')
}
</script>

<template>
  <div class="wb" data-testid="workbench-editor">
    <section class="pl-panel" data-pl-part="panel" aria-labelledby="wb-title">
      <header class="pl-panel__head wb-head" data-pl-part="panel-head">
        <h2 id="wb-title" class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.workbench_editor.title') }}</h2>
        <span class="pl-panel__sub" data-pl-part="panel-meta" data-testid="wb-version">
          {{ doc?.layout ? t('pipeline.workbench_editor.version', { n: doc.version }) : t('pipeline.workbench_editor.no_row') }}
        </span>
      </header>
      <p class="wb-line wb-note" data-pl-part="note">
        {{ isGlobal ? t('pipeline.workbench_editor.global_note') : t('pipeline.workbench_editor.project_note') }}
      </p>
      <p v-if="!isAdmin" class="wb-line wb-note" data-testid="wb-readonly">{{ t('pipeline.workbench_editor.readonly') }}</p>
      <p v-if="error" class="wb-line wb-fail" role="alert" data-testid="wb-error">{{ error }}</p>
      <div v-if="doc" class="wb-line wb-theme">
        <span class="wb-theme-label">{{ t('pipeline.workbench_editor.theme') }}</span>
        <Select
          v-model="theme" :options="themeOptions" :disabled="!isAdmin || busy" data-pl-part="input"
          :aria-label="t('pipeline.workbench_editor.theme')" data-testid="wb-theme"
        />
        <span class="wb-hint">{{ t('pipeline.workbench_editor.theme_hint') }}</span>
      </div>
      <div v-if="doc && isAdmin" class="wb-line">
        <ExtensionTemplatePicker kind="layout_presets" :project-id="scopeId" @applied="presetApplied" />
      </div>
      <footer v-if="doc && isAdmin" class="pl-panel__foot wb-foot" data-pl-part="panel-foot">
        <Button variant="primary" size="sm" :disabled="!dirty || busy" data-testid="wb-save" @click="save">
          {{ t('common.actions.save') }}
        </Button>
        <Button variant="secondary" size="sm" :disabled="!dirty || busy" data-testid="wb-discard" @click="adopt(doc)">
          {{ t('pipeline.workbench_editor.discard') }}
        </Button>
        <Button
          variant="ghost" size="sm" data-pl-tone="danger" :disabled="!doc.layout || busy"
          data-testid="wb-reset" @click="reset"
        >{{ isGlobal ? t('pipeline.workbench_editor.reset_global') : t('pipeline.workbench_editor.reset_project') }}</Button>
      </footer>
    </section>
    <template v-if="doc">
      <WorkbenchComponentLibrary v-if="isAdmin" :project-id="scopeId" :busy="busy || dirty" :refresh="componentsChanged" @working="busy = $event" />
      <div class="wb-studio">
        <div class="wb-controls">
          <WorkbenchSlotList
            v-for="slot in EDITABLE_SLOTS" :key="slot" :slot-id="slot" :rows="rowsOf(slot)"
            :customized="customized(slot)" :can-write="isAdmin" :busy="busy"
            @update="edit(slot, $event)"
          />
        </div>
        <WorkbenchPreview :rows="previewRows" :project-id="scopeId" :theme="previewTheme" :dirty="dirty" />
      </div>
    </template>
  </div>
</template>

<style scoped>
.wb { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.wb-studio { display: grid; grid-template-columns: minmax(0, 1fr) minmax(0, 1fr); align-items: start; gap: 1rem; }
.wb-controls { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.wb-line { padding: 0.65rem 1.1rem 0.8rem; border-top: 1px solid var(--color-border-subtle); font-size: 12.5px; }
.wb-note { color: var(--color-fg-muted); }
.wb-fail { color: var(--color-danger); }
.wb-theme { display: flex; flex-wrap: wrap; align-items: center; gap: 0.6rem; }
.wb-theme-label { font-size: 11px; font-weight: 600; color: var(--color-fg-subtle); }
.wb-hint { font-size: 12px; color: var(--color-fg-muted); }
.wb-foot { display: flex; flex-wrap: wrap; gap: 0.5rem; padding: 0.75rem 1.1rem; }
@media (max-width: 1200px) {
  .wb-studio { grid-template-columns: minmax(0, 1fr); }
  .wb-controls { order: 1; }
}
</style>

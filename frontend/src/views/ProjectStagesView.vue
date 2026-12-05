<script setup>
// A project's settings page — the language its task runs write in, the step
// stages a feature filed under it can open, and each stage's prompt. `/projects/default` is the global list:
// features with no project read it, and a project copies it on its first write.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import api from '../api'
import Card from '../components/Card.vue'
import ExtensionTemplatePicker from '../components/projects/ExtensionTemplatePicker.vue'
import NewStageForm from '../components/projects/NewStageForm.vue'
import OutputLanguageField from '../components/projects/OutputLanguageField.vue'
import PromptLocaleField from '../components/projects/PromptLocaleField.vue'
import TaskPromptsSection from '../components/projects/TaskPromptsSection.vue'
import WorkbenchEditor from '../components/projects/WorkbenchEditor.vue'
import StageRow from '../components/projects/StageRow.vue'
import { useConfirm } from '../composables/useConfirm'
import { useFlash } from '../composables/useFlash'
import { usePipelineHeaderPublisher } from '../composables/usePipelineHeader'
import { useProjectStages, stagesPath } from '../composables/useProjectStages'
import { useProjects } from '../composables/useProjects'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const publish = usePipelineHeaderPublisher()
const { confirm } = useConfirm()
const { flash } = useFlash()

const isDefault = computed(() => route.params.id === 'default')
const projectId = computed(() => (isDefault.value ? null : route.params.id))
const canWrite = computed(() => api.getStoredUser()?.role !== 'viewer')
// Copying an extension's stage template is an admin act (R6), unlike adding a stage.
const isAdmin = computed(() => api.getStoredUser()?.role === 'admin')
const PAGE_TABS = ['settings', 'workbench']
const tab = computed(() => (route.query.tab === 'workbench' ? 'workbench' : 'settings'))
const pickTab = next => router.replace({ query: { ...route.query, tab: next === 'settings' ? undefined : next } })

const { items: projects, ensure: ensureProjects, error: projectsError } = useProjects()
ensureProjects()
const project = computed(() => projects.value.find(p => String(p.id) === projectId.value) || null)
const title = computed(() => {
  if (isDefault.value) return t('pipeline.project_stages.default_title')
  return project.value?.name || t('pipeline.project_format.project_fallback', { id: projectId.value })
})
watch(() => t('pipeline.project_stages.subline', { title: title.value }), subline => publish({ subline }),
  { immediate: true })

const { stages, live, inherited, loading, error, load } = useProjectStages(projectId)
const archived = computed(() => stages.value.filter(s => s.archived_at))

// Either language field's save can move the locale a run resolves to.
const promptRev = ref(0)
const bumpPrompts = () => { promptRev.value += 1 }

const busy = ref(false)
const addError = ref('')
const form = ref(null)

// A write's answer is applied only while the page still names the project it
// was sent for.
async function write(request, { onDone } = {}) {
  if (busy.value) return null
  const sentFor = projectId.value
  busy.value = true
  try {
    const res = await request()
    if (res?.ok === false) {
      flash(res.msg || t('pipeline.project_stages.change_refused'), 'error')
      return null
    }
    if (sentFor === projectId.value) onDone?.(res)
    return res
  } catch (e) {
    flash(e?.message || String(e), 'error')
    return null
  } finally {
    busy.value = false
  }
}

const base = () => stagesPath(projectId.value)
const one = key => `${base()}/${encodeURIComponent(key)}`

async function add(payload) {
  addError.value = ''
  busy.value = true
  try {
    const res = await api.post(base(), payload)
    if (res?.ok === false) { addError.value = res.msg || t('pipeline.project_stages.stage_refused'); return }
    form.value?.reset()
    await load()
  } finally {
    busy.value = false
  }
}

// A refused edit re-reads too, so a row drops the draft the server would not take.
async function patch(key, body) {
  if (!(await write(() => api.patch(one(key), body), { onDone: load }))) load()
}

async function remove(stage) {
  const ok = await confirm(t('pipeline.project_stages.remove_title', { label: stage.label }),
    t('pipeline.project_stages.remove_body'),
    true)
  if (!ok) return
  await write(() => api.del(one(stage.key)), {
    onDone: (res) => {
      flash(t(res.archived ? 'pipeline.project_stages.archived_flash' : 'pipeline.project_stages.deleted_flash', { label: stage.label }), 'success')
      load()
    },
  })
}

function reorder(keys) {
  return write(() => api.put(`${base()}/order`, { keys }), {
    onDone: (res) => { stages.value = res.stages || stages.value; inherited.value = !!res.inherited },
  })
}

function moveTo(key, index) {
  const keys = live.value.map(s => s.key).filter(k => k !== key)
  keys.splice(Math.max(0, Math.min(index, keys.length)), 0, key)
  if (keys.join() === live.value.map(s => s.key).join()) return
  reorder(keys)
}

function nudge(stage, delta) {
  moveTo(stage.key, live.value.findIndex(s => s.key === stage.key) + delta)
}

const dragging = ref(null)
function onDragStart(stage, event) {
  dragging.value = stage.key
  event.dataTransfer.effectAllowed = 'move'
  event.dataTransfer.setData('text/plain', stage.key)
}
function onDrop(target) {
  const key = dragging.value
  dragging.value = null
  if (!key || key === target.key) return
  moveTo(key, live.value.findIndex(s => s.key === target.key))
}
</script>

<template>
  <div class="pj" data-testid="project-page" data-pl-part="settings">
    <section class="pl-panel pj-panel" data-pl-part="panel" data-testid="project-info" aria-labelledby="pj-title">
      <header class="pl-panel__head pj-head" data-pl-part="panel-head">
        <router-link to="/overview" class="pl-panel__link pj-back" data-pl-part="panel-link" data-pl-back>{{ t('pipeline.project_stages.back') }}</router-link>
        <h2 id="pj-title" class="pl-panel__title pj-name" data-pl-part="panel-title">{{ title }}</h2>
        <span class="pl-panel__sub" data-pl-part="panel-meta">{{ isDefault ? t('pipeline.project_stages.meta_default') : t('pipeline.project_stages.meta_project') }}</span>
        <router-link
          v-if="project" :to="`/repos/${encodeURIComponent(project.name)}`"
          class="pl-panel__link pj-repo" data-pl-part="panel-link" data-testid="project-info-repo"
        >{{ t('pipeline.project_stages.open_repo') }}</router-link>
      </header>
      <p v-if="isDefault" class="pj-line pj-note" data-pl-part="note">
        {{ t('pipeline.project_stages.global_note') }}
      </p>
      <dl v-else-if="project" class="pj-line pj-info">
        <dt data-pl-part="meta-label">{{ t('pipeline.project_stages.path') }}</dt>
        <dd><code class="pj-path" data-testid="project-info-path">{{ project.path }}</code></dd>
      </dl>
      <p v-else-if="projectsError" class="pj-line pj-fail" role="alert">{{ projectsError }}</p>
      <div v-if="isDefault || project" class="pj-line">
        <OutputLanguageField :project-id="projectId" :can-write="canWrite" @saved="bumpPrompts" />
      </div>
      <div v-if="project" class="pj-line">
        <PromptLocaleField
          :project-id="projectId" :can-write="canWrite" :refresh-key="promptRev" @saved="bumpPrompts"
        />
      </div>
    </section>

    <nav class="pj-tabs" role="tablist" :aria-label="t('pipeline.project_stages.tabs_aria')" data-pl-part="tabs">
      <button
        v-for="key in PAGE_TABS" :key="key" type="button" role="tab" class="pj-tab" data-pl-part="tab"
        :aria-selected="tab === key" :data-pl-on="tab === key || undefined" :data-testid="`project-tab-${key}`"
        @click="pickTab(key)"
      >{{ t(`pipeline.project_stages.tab_${key}`) }}</button>
    </nav>

    <WorkbenchEditor v-if="tab === 'workbench'" :project-id="projectId" />
    <template v-else>
    <TaskPromptsSection v-if="project" :project-id="projectId" :refresh-key="promptRev" />

    <section class="pl-panel pj-panel" data-pl-part="panel" data-testid="project-stages" aria-labelledby="pj-stages-title">
      <header class="pl-panel__head" data-pl-part="panel-head">
        <h2 id="pj-stages-title" class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.project_stages.stages') }}</h2>
        <span class="pl-panel__sub" data-pl-part="panel-meta" data-testid="project-stages-count">
          {{ t('pipeline.project_stages.count', { n: live.length }, live.length) }}
        </span>
        <span
          v-if="inherited && !isDefault" class="pj-inherited" data-pl-part="tag" data-pl-dashed
          data-testid="project-stages-inherited"
          :title="t('pipeline.project_stages.inherited_title')"
        >{{ t('pipeline.project_stages.inherited') }}</span>
      </header>
      <p v-if="loading && !stages.length" class="pl-panel__empty" data-pl-part="panel-empty">{{ t('common.status.loading') }}</p>
      <p v-else-if="error" class="pj-line pj-fail" role="alert" data-testid="project-stages-error">{{ error }}</p>
      <template v-else>
        <ol class="pj-list" data-testid="project-stages-live">
          <StageRow
            v-for="(stage, i) in live" :key="stage.key"
            :stage="stage" :position="i + 1" :can-write="canWrite" :busy="busy"
            :first="i === 0" :last="i === live.length - 1"
            :class="{ 'is-dragging': dragging === stage.key }"
            :draggable="canWrite && !busy"
            @dragstart="onDragStart(stage, $event)"
            @dragend="dragging = null"
            @dragover.prevent
            @drop.prevent="onDrop(stage)"
            @rename="patch(stage.key, { label: $event })"
            @role="patch(stage.key, { role: $event })"
            @prompt="patch(stage.key, { prompt: $event })"
            @remove="remove(stage)"
            @move="nudge(stage, $event)"
          />
        </ol>
        <template v-if="archived.length">
          <h3 class="pj-sub" data-pl-part="group-label">{{ t('pipeline.project_stages.archived_heading') }}</h3>
          <ul class="pj-list" data-testid="project-stages-archived">
            <StageRow v-for="stage in archived" :key="stage.key" :stage="stage" :can-write="canWrite" />
          </ul>
        </template>
      </template>
      <footer v-if="canWrite && !error" class="pl-panel__foot pj-foot" data-pl-part="panel-foot">
        <NewStageForm ref="form" :busy="busy" :error="addError" @add="add" />
        <ExtensionTemplatePicker v-if="isAdmin" kind="stage_templates" :project-id="projectId" @applied="load" />
      </footer>
    </section>
    </template>
  </div>
</template>

<style scoped>
.pj { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.pj-head { flex-wrap: wrap; row-gap: 0.25rem; }
.pj-back { margin-left: 0; }
.pj-name { min-width: 0; overflow-wrap: anywhere; }
.pj-repo { margin-left: auto; }
.pj-line { padding: 0.65rem 1.1rem 0.8rem; border-top: 1px solid var(--color-border-subtle); font-size: 12.5px; }
.pj-note { color: var(--color-fg-muted); }
.pj-fail { color: var(--color-danger); }
.pj-info { display: flex; align-items: baseline; gap: 0.6rem; min-width: 0; }
.pj-info dt { font-size: 11px; font-weight: 600; color: var(--color-fg-subtle); }
.pj-info dd { min-width: 0; overflow-wrap: anywhere; }
.pj-path { font-size: 12px; color: var(--color-fg-muted); }
.pj-inherited {
    font-size: 11px; padding: 0 0.45rem; border: 1px dashed var(--color-border-strong, var(--color-border));
    border-radius: var(--radius-sm); color: var(--color-fg-muted);
}
.pj-list { margin: 0; padding: 0; list-style: none; }
.pj-list :deep(.is-dragging) { opacity: 0.4; }
.pj-sub {
    padding: 0.6rem 1.1rem 0.3rem; border-top: 1px solid var(--color-border);
    font-size: 11px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: var(--color-fg-subtle);
}
.pj-foot { padding: 0.75rem 1.1rem; }
.pj-tabs { display: flex; gap: 0.25rem; border-bottom: 1px solid var(--color-border); }
.pj-tab {
    padding: 0.4rem 0.8rem; margin-bottom: -1px; border-bottom: 2px solid transparent;
    font-size: 12.5px; color: var(--color-fg-muted); background: none; cursor: pointer;
}
.pj-tab[aria-selected="true"] { color: var(--color-fg); border-bottom-color: var(--color-accent, currentColor); font-weight: 600; }
.pj-tab:focus-visible { outline: 2px solid var(--color-accent, currentColor); outline-offset: 2px; }
.pj-back::before { content: "←"; margin-right: 0.3rem; }
</style>

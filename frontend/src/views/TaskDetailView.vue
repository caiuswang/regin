<script setup>
// One task, at its own URL.
//
// The sheets on the list are for acting; this is for reading and linking. A
// task referenced from a commit, an inbox message or a blocking-dependency
// list needs an address, and a modal has none.
import { computed, onMounted, provide, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../utils/enumLabel.js'
import { useRoute, useRouter } from 'vue-router'
import { closeRun, slotsFull, useRunSlots } from '../composables/useRunSlots.js'
import api from '../api'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import Card from '../components/Card.vue'
import CopyId from '../components/ui/CopyId.vue'
import Icon from '../components/ui/Icon.vue'
import TaskArmSheet from '../components/tasks/TaskArmSheet.vue'
import TaskBodyEditor from '../components/tasks/TaskBodyEditor.vue'
import TaskComments from '../components/tasks/TaskComments.vue'
import TaskImageGallery from '../components/tasks/TaskImageGallery.vue'
import TaskDepsEditor from '../components/tasks/TaskDepsEditor.vue'
import TaskEditSheet from '../components/tasks/TaskEditSheet.vue'
import TaskFeature from '../components/tasks/TaskFeature.vue'
import TaskKindChip from '../components/tasks/TaskKindChip.vue'
import TaskPriorityIcon from '../components/tasks/TaskPriorityIcon.vue'
import PlGlyph from '../components/pipeline/PlGlyph.vue'
import TaskRefusal from '../components/tasks/TaskRefusal.vue'
import FeatureDefects from '../components/features/FeatureDefects.vue'
import NewDefectDialog from '../components/defects/NewDefectDialog.vue'
import RefBacklinks from '../components/refs/RefBacklinks.vue'
import TaskPrimaryAction from '../components/tasks/TaskPrimaryAction.vue'
import TaskVerbMenu from '../components/tasks/TaskVerbMenu.vue'
import TaskRunHistory from '../components/tasks/TaskRunHistory.vue'
import TaskScheduleCard from '../components/tasks/TaskScheduleCard.vue'
import LaunchPromptPreview from '../components/tasks/LaunchPromptPreview.vue'
import TaskNextAttempt from '../components/tasks/TaskNextAttempt.vue'
import { priorityMeta, statusGlyph, taskRef } from '../utils/taskMeta.js'
import { localStamp, utcTitle } from '../utils/time.js'
import { taskStatusColor } from '../composables/useBadgeColor.js'
import { useConfirm } from '../composables/useConfirm.js'
import { useProjects } from '../composables/useProjects.js'
import { useTaskVerbs } from '../composables/useTaskVerbs.js'
import { useAttachments } from '../composables/useAttachments.js'
import { useTaskMutations } from '../composables/useTasks.js'
import { rememberedQuery } from '../composables/usePipelineTabState'
import { useDetailBack } from '../composables/useDetailBack'
import { usePipelineLive } from '../composables/usePipelineEvents'
import { useFlash } from '../composables/useFlash'
import { taskTitle } from '../utils/taskTitle.js'

const i18n = useI18n()
const { t, te } = i18n
const router = useRouter()
const route = useRoute()
const { byId, ensure: ensureProjects } = useProjects()
const { confirm } = useConfirm()
const { remove } = useTaskMutations()
const {
  items: imageItems, busy: imagesBusy, error: imagesError,
  bind: bindImages, add: addImages, remove: removeImage,
} = useAttachments()

const task = ref(null)
const loading = ref(true)
// The body editor's focus layout leaves the page to the body: set by the
// editor, read here to hide every other card.
const editorFocus = ref(false)
provide('editorFocus', editorFocus)
const error = ref('')
const sheet = ref(route.hash.startsWith('#run-') ? 'runs' : '')

const id = computed(() => Number(route.params.id))

// The list you opened this row from, not the default one: the back link
// carries the query the tab was last left under, so a filter, a search or a
// scope survives the round trip. An arrival by deep link has none, and the
// bare path is the right answer there.
const back = useDetailBack(() => ({ to: { path: '/tasks', query: rememberedQuery('/tasks') },
  label: t('pipeline.task_detail_view.back_tasks') }))

const project = computed(() => task.value ? byId(task.value.project_id) : null)

const user = api.getStoredUser()
// Read off the stored role here, never off a field in the payload — a payload
// that varied by role would make one cache entry wrong for the next reader.
const canWrite = computed(() => user?.role !== 'viewer')

// The feature this task is a step of, resolved server-side and carrying its
// own title — the authority for what is being delivered. A task's title says
// what this step does, and the two diverge.
const feature = ref(null)
const featureTitle = computed(() => feature.value?.title || task.value?.feature_title || '')

// The shell's create dialogs prefill from the strip's scope, not from a row,
// so the page owns its own report dialog — opened on the task's feature, if any.
const reporting = ref(false)
const reportFeature = computed(() => {
  const id = task.value?.feature_id
  if (!id) return null
  const named = { id, title: featureTitle.value || `#${id}` }
  return feature.value && 'project_name' in feature.value
    ? { ...named, project_name: feature.value.project_name } : named
})
const { flash } = useFlash()
function defectReported({ defect, outcome }) {
  const key = `${outcome === 'deduped' ? 'matched' : 'reported'}_${defect.feature_id ? 'on_feature' : 'in_triage'}`
  flash(t(`pipeline.task_detail_view.defect.${key}`, { id: defect.id, feature: defect.feature_id }), 'success',
    { link: { to: `/defects/${defect.id}`, label: t('common.actions.open') } })
}

// What a step with no written instructions is for — its kind says it, and an
// empty body would otherwise read as a step with nothing to do.
const DELIVERABLE = {
  spec: fid => t('pipeline.task_detail_view.deliverable.spec', { fid }),
  build: () => t('pipeline.task_detail_view.deliverable.build'),
  fix: () => t('pipeline.task_detail_view.deliverable.fix'),
}
const deliverable = computed(
  () => DELIVERABLE[task.value?.kind]?.(task.value.feature_id) || '')

// The parameters the NEXT attempt will spend. They used to be three columns on
// the task; an attempt is what spends them, so they live on an `armed` run row
// and this is that row.
const armed = ref(null)
// `armed`, else the newest attempt — what a rerun or a repeating schedule
// spends when nothing is armed.
const launchParams = ref(null)
// The statuses `store.arm_task` accepts (ARMABLE_FROM), minus `idea`, which
// has no launch parameters to show yet.
const canEditLaunchParams = computed(() =>
  canWrite.value && ['armed', 'done', 'failed'].includes(task.value?.status))
const previewKey = computed(() => JSON.stringify([
  task.value?.updated_at, task.value?.status, armed.value?.id, armed.value?.params]))

// The same primary action and ⋯ menu every other surface offers for this
// state (feature #119 R4a), through the same routes.
const { refusals, liveness, busyId, act: actOn, syncLiveness, releaseTrace } = useTaskVerbs(load, {
  openSheet: (kind) => { sheet.value = kind },
})

// A finished task whose session nobody closed still holds a run slot; the
// registry is the authority on that, so the banner reads the slot list.
const { slots, load: loadSlots } = useRunSlots()
const openSession = computed(() => (['done', 'failed'].includes(task.value?.status)
  ? (slots.value?.holders || []).find(h => h.task_id === task.value.id) || null
  : null))
const closingSession = ref(false)
async function closeSession() {
  closingSession.value = true
  const traceId = openSession.value.trace_id
  const refused = await closeRun(traceId)
  closingSession.value = false
  if (refused) flash(refused, 'error')
  else {
    releaseTrace(traceId)
    flash(t('pipeline.task_detail_view.session_closed', { id: task.value.id }), 'success')
  }
  await loadSlots()
}

// Delete leaves an address that can now only 404, so it is the one verb the
// page answers itself.
function act(verb) {
  return verb === 'delete' ? deleteTask() : actOn(verb, task.value)
}

// Archive/Restore is the header's, and ⋯ omits it; drawn only where the
// server's menu for this state offers it — a running task cannot be archived.
const shelfVerb = computed(() => {
  const menu = task.value?.menu || []
  return ['restore', 'archive'].find(v => menu.includes(v)) || ''
})

// Audit facts on one line; the line truncates in a narrow sidebar, so its
// title carries every fact with the UTC stamps.
const metaLine = computed(() => [
  enumLabel(i18n, 'task_source', task.value.source),
  t('pipeline.task_detail_view.meta_created', { when: localStamp(task.value.created_at) }),
  t('pipeline.task_detail_view.meta_updated', { when: localStamp(task.value.updated_at) }),
].join(' · '))
const metaTitle = computed(() => [
  enumLabel(i18n, 'task_source', task.value.source),
  t('pipeline.task_detail_view.meta_created', { when: utcTitle(task.value.created_at) }),
  t('pipeline.task_detail_view.meta_updated', { when: utcTitle(task.value.updated_at) }),
].join('\n'))

// The pixel theme's tag tones (tasks.css): a hue only where the status is
// one the operator must act on or watch.
const STATUS_TONE = { running: 'run', failed: 'fail', queued: 'warn' }
const statusTone = computed(() => STATUS_TONE[task.value?.status])

const statusLabel = computed(() => {
  const key = `pipeline.task_status.${task.value?.status}`
  return te(key) ? t(key) : task.value?.status
})

// `quiet` keeps the page on screen: an event re-read must not flash "Loading…".
// An event re-read can still be in flight when the route moves to another
// task, so every answer is checked against the id it was asked for.
async function load({ quiet = false } = {}) {
  const want = id.value
  if (!quiet) loading.value = true
  error.value = ''
  try {
    const data = await api.get(`/tasks/${want}`)
    if (want !== id.value) return
    task.value = data.task
    // The detail read already carries `task.attachments`, so
    // binding here costs no extra round trip for the list — only the bytes.
    // Not on a quiet re-read: binding resets the strip and re-fetches every blob.
    if (!quiet) bindImages(data.task)
    // Both off the same read. A second request would be a round trip to learn
    // something the row's own route already knows.
    feature.value = data.feature || null
    armed.value = data.armed || null
    launchParams.value = data.launch_params || null
    await Promise.all([syncLiveness([data.task]),
      ['done', 'failed'].includes(data.task.status) ? loadSlots() : null])
  } catch (e) {
    if (want !== id.value) return
    error.value = e.status === 404
      ? t('pipeline.task_detail_view.not_found', { ref: taskRef({ id: want }) })
      : (e.message || String(e))
  } finally {
    if (want === id.value) loading.value = false
  }
}

// Back to the list rather than staying on an address that can now only 404.
async function deleteTask() {
  const ok = await confirm(
    t('pipeline.task_verbs.delete_title'),
    t('pipeline.task_detail_view.delete_body', { title: taskTitle(task.value, featureTitle.value) }), true)
  if (!ok) return
  if (await remove(task.value)) back.leave()
}

watch(() => route.hash, hash => { if (hash.startsWith('#run-')) sheet.value = 'runs' })
watch(id, () => load())
usePipelineLive(() => load({ quiet: true }))
onMounted(() => { ensureProjects(); load() })
</script>

<template>
  <div :class="['space-y-4 td-page', { 'is-editor-focus': editorFocus }]" data-pl-part="task-page">
    <header class="page-header td-header" data-pl-part="page-head">
      <div class="page-header-text">
        <div class="page-eyebrow">
          <router-link v-slot="{ href }" :to="back.to.value" custom>
            <a :href="href" class="td-back focus-visible:outline-2 focus-visible:outline-blue-500" data-testid="detail-back" data-pl-part="ledger-back" @click="back.go">
              <Icon name="chevron-left" :size="12" />
              {{ back.label.value }}
            </a>
          </router-link>
        </div>
        <h1 class="page-title" data-pl-part="page-title">
          <span class="td-ref" data-pl-part="row-id">{{ taskRef({ id }) }}</span>
          {{ task ? taskTitle(task, featureTitle) : '…' }}
        </h1>
        <div v-if="task && (task.feature_id || deliverable)" class="td-kind" data-pl-part="kind-row">
          <TaskKindChip :kind="task.kind" />
          <router-link
            v-if="task.feature_id" class="td-feature" :to="`/features/${task.feature_id}`"
            data-testid="task-detail-feature" data-pl-part="feature-link"
          >#{{ task.feature_id }} {{ featureTitle }}</router-link>
        </div>
      </div>
      <div v-if="task" class="td-actions" data-testid="task-detail-actions" data-pl-part="page-actions">
        <TaskPrimaryAction
          :task="task"
          :liveness="liveness[task.id] || null"
          :busy="busyId === task.id || slotsFull(refusals[task.id])"
          :can-write="canWrite"
          @verb="act"
        />
        <Button
          v-if="canWrite" variant="ghost" data-testid="task-detail-report-defect"
          @click="reporting = true"
        >
          <Icon name="alert-triangle" :size="13" />
          <span>{{ t('pipeline.task_detail_view.report_defect') }}</span>
        </Button>
        <Button variant="ghost" data-testid="task-detail-runs" @click="sheet = 'runs'">
          <Icon name="list" :size="13" />
          <span>{{ t('pipeline.task_detail_view.runs') }}</span>
        </Button>
        <Button
          v-if="canWrite && shelfVerb"
          variant="ghost"
          :disabled="busyId === task.id"
          :data-testid="`task-detail-${shelfVerb}`"
          @click="act(shelfVerb)"
        >
          <Icon :name="shelfVerb === 'archive' ? 'archive' : 'refresh-cw'" :size="13" />
          <span>{{ t(shelfVerb === 'archive' ? 'pipeline.task_verbs.label.archive' : 'pipeline.task_verbs.label.restore') }}</span>
        </Button>
        <TaskVerbMenu
          v-if="canWrite" :task="task" :busy="busyId === task.id"
          :omit="['archive', 'restore']" @verb="act"
        />
      </div>
    </header>

    <NewDefectDialog
      v-if="canWrite" v-model:open="reporting" :feature="reportFeature"
      @created="defectReported"
    />

    <div v-if="loading" class="empty-state">{{ t('common.status.loading') }}</div>
    <div v-else-if="error" class="empty-state" role="alert" data-testid="task-detail-error">
      {{ error }}
    </div>

    <template v-else-if="task">
      <div v-if="openSession" class="td-open-session" role="status" data-testid="task-open-session" data-pl-part="notice" data-tone="warn">
        <span>{{ t('pipeline.task_detail_view.session_open', { phase: openSession.phase }) }}</span>
        <Button
          v-if="canWrite && openSession.phase === 'idle'" variant="secondary" size="sm"
          :disabled="closingSession" data-testid="task-open-session-close"
          @click="closeSession"
        >{{ t('pipeline.task_detail_view.close_session') }}</Button>
      </div>
      <TaskRefusal
        v-if="refusals[task.id]"
        :refusal="refusals[task.id]"
        @released="loadSlots"
        @focus="id => router.push(`/tasks/${id}`)"
      />
      <div class="td-layout" data-testid="task-layout">
        <div class="td-main" data-testid="task-main">
          <!-- Rendered, because a task body is an authored document a feature's
               spec lives in; edited so untouched blocks keep their exact bytes
               (`editor/MarkdownEditor` says how), because it is also an input an
               agent reads back. Deliberately NOT the
               rule an agent's launch brief follows (c6efe72a) — that one is input
               text full of paths and fenced source, where every `*` and `#` is a
               literal a renderer would eat. -->
          <TaskBodyEditor
            :task="task" :images="imageItems" :can-write="canWrite" :attach="addImages"
            :empty-text="deliverable" data-pl-part="sheet" @saved="load"
          >
            <TaskImageGallery
              :items="imageItems"
              :busy="imagesBusy"
              :error="imagesError"
              :can-write="canWrite"
              @pick="addImages"
              @remove="removeImage"
            />
          </TaskBodyEditor>

          <TaskComments
            :task-id="task.id" :can-write="canWrite"
            :project="task.project_id ?? null" :feature="task.feature_id ?? null"
          />
        </div>

        <aside class="td-aside" data-testid="task-aside" :aria-label="t('pipeline.task_detail_view.facts_title')">
          <Card data-testid="task-facts" data-pl-part="sheet">
            <dl class="td-facts" data-pl-part="task-facts">
              <div class="td-fact">
                <dt>{{ t('pipeline.task_detail_view.fact.status') }}</dt>
                <!-- The execution lifecycle, and only that. The done-claim moved
                     to the feature's own page: a task's status is what a run
                     settling writes, and one control carrying both axes is what
                     let a settling run ship a feature nobody claimed. -->
                <dd class="td-status">
                  <PlGlyph :kind="statusGlyph(task.status)" :scale="2" data-testid="task-status-glyph" />
                  <Badge :color="taskStatusColor(task.status)" :label="statusLabel"
                         data-pl-part="tag" :data-tone="statusTone" />
                </dd>
              </div>
              <div class="td-fact">
                <dt>{{ t('pipeline.task_detail_view.fact.priority') }}</dt>
                <dd class="td-priority">
                  <TaskPriorityIcon :value="task.priority" />
                  {{ priorityMeta(task.priority).label }}
                </dd>
              </div>
              <div class="td-fact">
                <dt>{{ t('pipeline.task_detail_view.fact.project') }}</dt>
                <dd>
                  <Badge v-if="project" color="cyan" :label="project.name" data-pl-part="tag" />
                  <span v-else class="td-none">{{ t('pipeline.task_meta.no_project') }}</span>
                </dd>
              </div>
              <div v-if="task.tags.length" class="td-fact">
                <dt>{{ t('pipeline.task_detail_view.fact.tags') }}</dt>
                <dd class="td-tags">
                  <Badge v-for="tag in task.tags" :key="tag" color="purple" :label="tag" data-pl-part="tag" />
                </dd>
              </div>
              <div v-if="task.fixes_defects?.length" class="td-fact">
                <dt>{{ t('pipeline.task_detail_view.fact.fixes') }}</dt>
                <dd class="td-tags" data-testid="task-fixes-defects">
                  <router-link v-for="d in task.fixes_defects" :key="d"
                               class="td-defect" :to="`/defects/${d}`"
                  >{{ t('pipeline.task_verbs.defect_link', { id: d }) }}</router-link>
                </dd>
              </div>
            </dl>
            <!-- Audit facts, not working ones: one quiet line instead of a row
                 each beside status and priority. -->
            <p class="td-meta" data-testid="task-meta" data-pl-part="task-meta">
              <span class="td-meta-id">#<CopyId :value="String(task.id)" :label="t('pipeline.task_detail_view.copy_id')" /></span>
              <span class="td-meta-text" :title="metaTitle">· {{ metaLine }}</span>
            </p>
          </Card>

          <TaskScheduleCard
            v-if="task.status !== 'archived'" :key="task.id" :task="task"
            :armed="armed" :can-write="canWrite" data-pl-part="sheet" @changed="load({ quiet: true })"
            @arm="sheet = 'arm'"
          />

          <!-- An attempt's parameters, not the task's: a rerun under
               different ones is a second run row, which is what retired
               "a sub-task is a rerun". -->
          <TaskNextAttempt
            v-if="launchParams" :source="launchParams"
            :editable="canEditLaunchParams" data-pl-part="sheet" @edit="sheet = 'arm'"
          />

          <LaunchPromptPreview :task-id="task.id" :refresh-key="previewKey" />

          <TaskFeature
            :task-id="task.id" :feature="feature" :can-write="canWrite"
            data-pl-part="sheet" @changed="load"
          >
            <FeatureDefects
              :feature="feature" :fix-task-id="task.id" :can-write="canWrite" bare
              @report="reporting = true"
            />
          </TaskFeature>

          <RefBacklinks :target="`task:${task.id}`" testid="task-backlinks" data-pl-part="sheet" />
        </aside>
      </div>

      <TaskEditSheet
        v-if="sheet === 'edit'"
        :task="{ ...task, feature_title: featureTitle }"
        @close="sheet = ''"
        @saved="() => { sheet = ''; load() }"
      />
      <!-- The pending attempt rides in with the task: without it the sheet
           seeds from the last arm remembered in this browser, and re-arming
           would silently re-aim the attempt at another task's branch. -->
      <TaskArmSheet
        v-else-if="sheet === 'arm'"
        :task="{ ...task, armed }"
        @close="sheet = ''"
        @armed="() => { sheet = ''; load() }"
      />
      <TaskDepsEditor
        v-else-if="sheet === 'deps'"
        :task="task"
        @close="sheet = ''"
        @saved="() => { sheet = ''; load() }"
      />
      <TaskRunHistory
        v-else-if="sheet === 'runs'"
        :task="task"
        @close="sheet = ''"
      />
    </template>
  </div>
</template>

<style scoped>
.td-page.is-editor-focus > :deep(:not(:has(.md-editor.is-focus))) { display: none; }
.td-page.is-editor-focus .td-aside,
.td-page.is-editor-focus .td-main > :deep(:not(:has(.md-editor.is-focus))) { display: none; }
.td-page.is-editor-focus .td-layout { grid-template-columns: minmax(0, 1fr); }
/* Content on the left, the task's properties and run controls on the right.
   Narrow, the sidebar follows the content as one column. */
.td-layout { display: grid; grid-template-columns: minmax(0, 1fr); gap: 1rem; align-items: start; }
.td-main, .td-aside { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
@media (min-width: 1024px) {
    .td-layout { grid-template-columns: minmax(0, 1fr) minmax(17rem, 22rem); }
}
.td-open-session {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    padding: 0.5rem 0.75rem;
    font-size: 0.8125rem;
    color: var(--color-fg);
    background: var(--color-warning-soft);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
}
.td-back {
    display: inline-flex;
    align-items: center;
    gap: 0.125rem;
    color: var(--color-fg-subtle);
    text-decoration: none;
}
.td-back:hover { color: var(--color-fg); }
.td-ref {
    font-family: var(--font-mono, ui-monospace, monospace);
    color: var(--color-fg-faint);
    margin-right: 0.375rem;
}
.td-kind {
    display: flex;
    align-items: center;
    gap: 0.375rem;
    margin-top: 0.25rem;
    min-width: 0;
}
.td-feature {
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
    text-decoration: none;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.td-feature:hover { color: var(--color-primary); }
/* Not .page-header's wrap: that places the actions by title length.
   Here their column is fixed by viewport width alone. */
.td-header {
    display: grid;
    grid-template-columns: minmax(0, 1fr) auto;
    align-items: start;
}
.td-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 0.375rem; }
@media (max-width: 1023.98px) {
    .td-header { grid-template-columns: minmax(0, 1fr); }
    .td-actions { justify-content: flex-start; }
}
.td-facts {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(7.5rem, 1fr));
    gap: 0.75rem;
}
.td-fact dt {
    font-size: 0.6875rem;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--color-fg-faint);
    margin-bottom: 0.25rem;
}
.td-fact dd {
    font-size: 0.8125rem;
    color: var(--color-fg);
    overflow-wrap: anywhere;
}
.td-priority, .td-status { display: flex; align-items: center; gap: 0.375rem; }
.td-tags { display: flex; flex-wrap: wrap; gap: 0.25rem; }
.td-none { color: var(--color-fg-faint); }
.td-defect { font-family: var(--font-mono, monospace); color: var(--color-primary); }
.td-meta {
    display: flex;
    align-items: center;
    gap: 0.25rem;
    margin-top: 0.75rem;
    font-size: 0.75rem;
    color: var(--color-fg-faint);
}
.td-meta-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.td-meta-id { display: inline-flex; align-items: center; font-family: var(--font-mono, ui-monospace, monospace); }
</style>

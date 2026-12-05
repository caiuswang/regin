<script setup>
import BatchArmSheet from '../tasks/BatchArmSheet.vue'
// The tasks that are this feature's steps — listed, and captured.
//
// The edge existed in the data layer the whole time (`agent_tasks.feature_id`
// is a single column, and `GET /api/tasks?feature_id=` already filters on it);
// what was missing was the direction. Without it the path that starts at a
// feature broke at its second step, and the operator had to begin at the task
// board and work backwards.
//
// Listing is scoped SERVER-side. A client-side filter over one keyset page
// answers a different question than this heading claims to ask.
//
// No create form either: `+ task` asks the page for the shell's composer, so a
// step captured here carries every field a capture anywhere else does.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import api from '../../api'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Checkbox from '../ui/Checkbox.vue'
import FeatureTaskBulkBar from './FeatureTaskBulkBar.vue'
import FeatureTaskMenu from './FeatureTaskMenu.vue'
import FeatureTaskMoveDialog from './FeatureTaskMoveDialog.vue'
import TaskPrimaryAction from '../tasks/TaskPrimaryAction.vue'
import TaskVerbMenu from '../tasks/TaskVerbMenu.vue'
import TaskRefusal from '../tasks/TaskRefusal.vue'
import TaskSheets from '../tasks/TaskSheets.vue'
import FeatureStepDialog from './FeatureStepDialog.vue'
import FeatureTaskSessions from './FeatureTaskSessions.vue'
import Icon from '../ui/Icon.vue'
import TaskKindChip from '../tasks/TaskKindChip.vue'
import TaskStatusIcon from '../tasks/TaskStatusIcon.vue'
import { TASKS_ANCHOR, tasksListLink } from '../../utils/featureLinks'
import { sessionsByTask } from '../../utils/ledgerFormat'
import { taskTitle } from '../../utils/taskTitle.js'
import { useProjectStages } from '../../composables/useProjectStages'
import { offersArm, useFeatureTaskVerbs } from '../../composables/useFeatureTaskVerbs.js'

const props = defineProps({
  featureId: { type: Number, required: true },
  canWrite: { type: Boolean, default: false },
  projectId: { type: Number, default: null },
  // Transcribed slices are the feature's build; a second Build step beside
  // them would be a second way to build one feature.
  hasSlices: { type: Boolean, default: false },
  // The ledger's session rows — the Sessions card's own list, regrouped here
  // by the task whose run produced each one.
  sessions: { type: Array, default: () => [] },
  canOpenTrace: { type: Boolean, default: true },
  // A selector the head's links and verbs are teleported into, so a page
  // with a heading row of its own draws no second row above the list.
  actionsTarget: { type: String, default: null },
})
// `changed`: a row verb wrote. The page re-reads every list it draws, this one
// included, so the section's count and the overview's facts move together.
const emit = defineEmits(['counted', 'new-task', 'changed'])
const router = useRouter()
const { t, te } = useI18n()
const statusLabel = (status) => (te(`pipeline.task_status.${status}`) ? t(`pipeline.task_status.${status}`) : status)

const items = ref([])
const loading = ref(true)
const loadError = ref('')
const stepOpen = ref(false)
const stepStage = ref(null)
const byTask = computed(() => sessionsByTask(props.sessions))

const selected = ref([])
const verbs = useFeatureTaskVerbs(() => props.featureId, () => emit('changed'), {
  armed: (id) => { selected.value = selected.value.filter(x => x !== id) },
})
const { refusals, busy, busyId, executionRefusals, sheet, moving } = verbs
const actionBusy = computed(() => busy.value || busyId.value != null)
const chosen = computed(() => items.value.filter(task => selected.value.includes(task.id)))
const armable = computed(() => chosen.value.filter(offersArm))
function toggle(id, on) {
  selected.value = on ? [...selected.value, id] : selected.value.filter(x => x !== id)
}
// A moved row leaves the selection by leaving the list (`load` prunes it), an
// armed one as its sheet reports it; a refused or skipped one stays selected.
const armSelected = () => verbs.armMany(chosen.value)
const sheetKey = computed(() => (sheet.value ? `${sheet.value.kind}:${sheet.value.task?.id || 'batch'}` : ''))

// Creation order, oldest first, and no regrouping by kind: grouping put a new
// fix task after the build step but ahead of every free-form task, so the row
// just created landed mid-list. In creation order a new step is always the
// last row. The size is the server's ceiling because oldest-first paging
// would push the newest row off the only page this card reads.
const LIST_QUERY = 'sort=created:asc&size=200'

// One button per live stage of the feature's project, in the project's order.
// An archived stage loses its button; the tasks it opened stay listed below.
const { live: liveStages, error: stagesError } = useProjectStages(() => props.projectId)
const stageVerbs = computed(() => liveStages.value
  .filter(stage => !(props.hasSlices && stage.role === 'build')))

// One step per stage per feature: a stage whose step exists is a link to it,
// not a second one. Matched by the stage's own key, not by kind — transcribed
// slice tasks are `build` too, and are not the Build step.
function startStep(stage) {
  const key = `feature:${props.featureId}:${stage.key}`
  const existing = items.value.find(task => task.external_id === key)
  if (existing) return router.push(`/tasks/${existing.id}`)
  stepStage.value = stage
  stepOpen.value = true
}

async function load() {
  const want = props.featureId
  loading.value = true
  loadError.value = ''
  try {
    const body = await api.get(`/tasks?feature_id=${want}&${LIST_QUERY}`)
    if (want !== props.featureId) return
    items.value = body.items || []
    const present = new Set(items.value.map(task => task.id))
    selected.value = selected.value.filter(id => present.has(id))
    verbs.prune(present)
    const done = items.value.filter(task => task.status === 'done').length
    emit('counted', { done, total: items.value.length })
  } catch (e) {
    if (want === props.featureId) loadError.value = e?.message || String(e)
  } finally {
    if (want === props.featureId) loading.value = false
  }
}
watch(() => props.featureId, load, { immediate: true })
defineExpose({ load })

</script>

<template>
  <Card :id="TASKS_ANCHOR" :class="{ 'is-workbench': actionsTarget }" data-testid="feature-tasks">
    <div :class="['ft-head', { 'is-moved': actionsTarget }]">
      <div>
        <h2 class="card-header ft-title">{{ t('misc.feature_tasks.title') }}</h2>
        <p class="ft-sub">{{ t('misc.feature_tasks.sub') }}</p>
      </div>
      <Teleport :to="actionsTarget || 'body'" :disabled="!actionsTarget" defer>
        <div class="ft-actions">
          <FeatureTaskBulkBar
            v-if="canWrite && chosen.length"
            :count="chosen.length" :armable="armable.length" :busy="actionBusy"
            @arm="armSelected" @move="verbs.startMove(chosen)" @clear="selected = []"
          />
          <div class="ft-links">
            <router-link
              :to="tasksListLink(featureId)"
              class="ft-link-out focus-visible:outline-2 focus-visible:outline-blue-500"
              data-testid="feature-tasks-open-list" data-pl-part="panel-link"
            >{{ t('misc.feature_tasks.open_list') }}</router-link>
          </div>
          <div v-if="canWrite" class="ft-verbs">
            <Button
              v-for="stage in stageVerbs" :key="stage.key"
              variant="secondary" size="sm" :data-testid="`feature-verb-${stage.key}`"
              @click="startStep(stage)"
            >{{ stage.label }}</Button>
            <Button
              variant="ghost" size="sm" class="ft-free" data-testid="feature-new-task"
              :aria-label="t('misc.feature_tasks.new_task')"
              @click="emit('new-task')"
            >
              <Icon name="plus" :size="11" />
              {{ t('misc.feature_tasks.new_task') }}
            </Button>
          </div>
        </div>
      </Teleport>
    </div>

    <FeatureStepDialog
      v-if="canWrite" v-model:open="stepOpen"
      :feature-id="featureId" :project="props.projectId" :stage="stepStage"
    />
    <p v-if="canWrite && stagesError" class="ft-fail" role="alert" data-testid="feature-stages-error">
      {{ t('misc.feature_tasks.stages_error', { error: stagesError }) }}
    </p>

    <!-- Only before the first read: a push re-read keeps the rows mounted. -->
    <p v-if="loading && !items.length" class="ft-note">{{ t('common.status.loading') }}</p>
    <p v-else-if="loadError" class="ft-fail" role="alert">{{ loadError }}</p>
    <p v-else-if="!items.length" class="ft-note" data-testid="feature-tasks-empty">
      {{ t('misc.feature_tasks.empty') }}
    </p>
    <div v-if="!loadError && items.length" class="ledger-grid">
      <div class="ft-row ledger-colhead" :class="{ 'is-editable': canWrite }" aria-hidden="true"
           data-pl-part="ledger-colhead" data-testid="feature-tasks-header">
        <span v-if="canWrite" class="ledger-cell" data-cell="pick" />
        <span class="ledger-cell" data-cell="id">{{ t('misc.feature_tasks.col.id') }}</span>
        <span class="ledger-cell" data-cell="title">{{ t('misc.feature_tasks.col.task') }}</span>
        <span class="ledger-cell" data-cell="state">{{ t('misc.feature_tasks.col.status') }}</span>
        <span class="ledger-cell ft-runs" data-cell="runs" />
        <span class="ledger-cell" data-cell="sessions">{{ t('misc.feature_tasks.col.sessions') }}</span>
      </div>
      <ul class="ledger-list" data-testid="feature-tasks-list">
        <li
          v-for="task in items" :key="task.id" class="ledger-row ft-row"
          :class="{ 'is-editable': canWrite, 'is-picked': selected.includes(task.id) }"
          data-pl-part="ledger-row"
          :data-testid="`feature-task-row-${task.id}`"
          :data-fix-open="task.fixes_open_defects?.length ? '' : undefined"
        >
          <span v-if="canWrite" class="ledger-cell ft-pick" data-cell="pick">
            <Checkbox
              :model-value="selected.includes(task.id)"
              :data-testid="`feature-task-pick-${task.id}`"
              @update:model-value="on => toggle(task.id, on)"
            ><span class="sr-only">{{ t('misc.feature_task_verbs.select_aria', { id: task.id }) }}</span></Checkbox>
          </span>
          <span class="ledger-cell" data-cell="state">
            <TaskStatusIcon :status="task.status" :size="13" />
            <span class="ft-status" :data-status="task.status" aria-hidden="true">{{ statusLabel(task.status) }}</span>
            <TaskKindChip :kind="task.kind" />
          </span>
          <span class="ledger-cell ledger-id" data-cell="id" data-pl-part="row-id">#{{ task.id }}</span>
          <router-link class="ledger-cell ft-link" :to="`/tasks/${task.id}`" data-cell="title"
                       :title="taskTitle(task)">
            <span class="ledger-ellipsis ft-name">{{ taskTitle(task) }}</span>
          </router-link>
          <span class="ledger-cell" data-cell="relations">
            <TaskPrimaryAction :task="task" :can-write="canWrite" :busy="actionBusy" @verb="v => verbs.act(v, task)" />
            <TaskVerbMenu v-if="canWrite" :task="task" :busy="actionBusy" @verb="v => verbs.act(v, task)" />
            <router-link
              v-if="task.waits_on"
              :to="`/tasks/${task.waits_on.id}`"
              class="ft-waits focus-visible:outline-2 focus-visible:outline-blue-500"
              :data-testid="`feature-task-waits-${task.id}`"
            >{{ t('misc.feature_tasks.waits_on', { id: task.waits_on.id }) }}<template v-if="(task.blocked_by?.length || 0) > 1">+{{ task.blocked_by.length - 1 }}</template></router-link>
            <router-link
              v-for="d in task.fixes_defects || []" :key="d"
              class="ledger-tag" :class="{ 'ledger-tag-amber': task.fixes_open_defects?.includes(d) }"
              :to="`/defects/${d}`" data-pl-part="tag"
              :data-tone="task.fixes_open_defects?.includes(d) ? 'warn' : undefined"
              :data-testid="`feature-task-fixes-${task.id}-${d}`"
            >{{ t('misc.feature_tasks.fixes', { id: d }) }}</router-link>
          </span>
          <span class="ledger-cell ft-runs" data-cell="runs">
            <template v-if="task.run_count">{{ t('misc.feature_tasks.runs', task.run_count) }}</template>
          </span>
          <FeatureTaskSessions
            :task-id="task.id" :rows="byTask.get(task.id) || []"
            :can-open-trace="canOpenTrace"
          />
          <span v-if="canWrite" class="ledger-cell ft-menu" data-cell="menu">
            <FeatureTaskMenu :task="task" :busy="actionBusy" @verb="v => verbs.act(v, task)" />
          </span>
          <TaskRefusal v-if="executionRefusals[task.id]" class="ft-refusal" :refusal="executionRefusals[task.id]" />
          <p
            v-if="refusals[task.id]" class="ft-fail ft-refusal" role="alert"
            :data-testid="`feature-task-refusal-${task.id}`"
          >{{ refusals[task.id] }}</p>
        </li>
      </ul>
    </div>
    <template v-if="canWrite">
      <!-- Keyed per task: an arm sheet reads its task once, at mount, so a
           queue that only swapped the prop would arm the next task with the
           previous one's draft. -->
      <BatchArmSheet v-if="sheet?.kind === 'batch-arm'" :tasks="sheet.tasks" @close="verbs.sheetClosed" @accepted="verbs.batchAccepted" />
      <TaskSheets v-else :key="sheetKey" :sheet="sheet" @close="verbs.sheetClosed" @done="verbs.sheetDone" />
      <FeatureTaskMoveDialog
        :tasks="moving" :feature-id="featureId"
        @close="moving = null" @picked="verbs.moveTo"
      />
    </template>
  </Card>
</template>

<style scoped>
.ft-head {
    display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between;
    gap: 0.75rem; margin-bottom: 0.6rem;
}
.ft-head.is-moved { display: none; }
.ft-title { margin-bottom: 0; }
.ft-verbs { display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; min-width: 0; }
.ft-free { font-size: 11px; color: var(--color-fg-muted); }
.ft-actions {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.75rem;
    margin-left: auto; min-width: 0;
}
.ft-links {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem;
    font-size: 12px;
}
.ft-link-out {
    color: var(--color-fg); font-weight: 500; text-decoration: none; padding-inline: 0.5rem;
}
.ft-link-out:hover { text-decoration: underline; }
.ft-waits {
    font-size: 11px; color: var(--color-info); text-decoration: none; flex: none;
}
.ft-waits:hover { text-decoration: underline; }
.ft-sub { font-size: 11.5px; color: var(--color-fg-subtle); }
.ft-note { margin: 0.4rem 0 0; font-size: 11.5px; color: var(--color-fg-muted); }
.ft-fail {
    margin: 0.4rem 0 0; font-size: 11.5px; color: var(--color-amber-800);
    background: var(--color-amber-50); border-radius: 0.4rem;
    padding: 0.25rem 0.45rem;
}
/* One grid for the header and every row, by area: the relations (waits on,
   fixes) sit under the title they qualify rather than in a track of their
   own, so the title gets the row's width. */
.ft-row {
    display: grid; align-items: center; column-gap: 0.6rem;
    grid-template-columns: 3.5rem minmax(0, 1fr) 7.5rem 4.5rem minmax(0, 10rem);
    grid-template-areas: "id title state runs sessions" ". relations . . .";
}
.ft-row.is-editable {
    grid-template-columns: 1.5rem 3.5rem minmax(0, 1fr) 7.5rem 4.5rem minmax(0, 10rem) 2.25rem;
    grid-template-areas: "pick id title state runs sessions menu" ". . relations . . . .";
}
.ft-row > [data-cell="pick"] { grid-area: pick; }
.ft-row > [data-cell="id"] { grid-area: id; }
.ft-row > [data-cell="title"] { grid-area: title; }
.ft-row > [data-cell="state"] { grid-area: state; }
.ft-row > [data-cell="runs"] { grid-area: runs; }
.ft-row > [data-cell="sessions"] { grid-area: sessions; justify-self: end; }
.ft-row > [data-cell="menu"] { grid-area: menu; justify-self: end; }
.ft-row > [data-cell="relations"] { grid-area: relations; flex-wrap: wrap; margin-top: 0.15rem; }
.ft-row > [data-cell="relations"]:empty { display: none; }
.ft-refusal { grid-column: 1 / -1; }
.ledger-colhead.ft-row { padding-block: 0.4rem; }
.ft-status { font-size: 11.5px; color: var(--color-fg-muted); }
.ft-row[data-fix-open] .ft-status { color: var(--color-fg); }
@container (max-width: 719.98px) {
    .ft-row {
        grid-template-columns: 3.5rem minmax(0, 1fr) 7rem minmax(0, 8rem);
        grid-template-areas: "id title state sessions" ". relations . .";
    }
    .ft-row.is-editable {
        grid-template-columns: 1.5rem 3.5rem minmax(0, 1fr) 7rem minmax(0, 8rem) 2.25rem;
        grid-template-areas: "pick id title state sessions menu" ". . relations . . .";
    }
    .ft-runs { display: none; }
}
/* A phone-width list stacks each task: pick, id and state on one line, the
   full title under them, then its relations and sessions — no column is
   narrow enough to break a title one word per line. */
@container (max-width: 559.98px) {
    .ft-row {
        grid-template-columns: auto minmax(0, 1fr);
        grid-template-areas: "id state" "title title" "relations relations" "sessions sessions";
        row-gap: 0.2rem;
    }
    .ft-row.is-editable {
        grid-template-columns: 1.5rem auto minmax(0, 1fr) 2.25rem;
        grid-template-areas: "pick id state menu" ". title title title"
                             ". relations relations relations" ". sessions sessions sessions";
    }
    .ft-row > [data-cell="sessions"] { justify-self: start; }
    .ft-row > [data-cell="sessions"]:not(:has(*)) { display: none; }
    .ft-row .ft-name { white-space: normal; }
    .ledger-colhead.ft-row { display: none; }
}
/* On the workbench the section heading is the card's head, so the card is
   only the list's frame: rows run to its edges and own their padding. */
.card.is-workbench { padding: 0; overflow: hidden; }
.is-workbench .ledger-list { margin: 0; }
.is-workbench .ft-row { padding-inline: 1.125rem; column-gap: 0.625rem; }
.is-workbench .ledger-row.ft-row { padding-block: 0.625rem; border-bottom: 1px solid var(--color-border-subtle); }
.is-workbench .ledger-row.ft-row:last-child { border-bottom: 0; }
.is-workbench .ledger-colhead.ft-row {
    padding-block: 0.5rem; border-bottom: 1px solid var(--color-border-subtle);
    font-family: var(--font-mono); font-size: 11px; font-weight: 500;
    letter-spacing: 0.08em; color: var(--color-fg-subtle);
}
.is-workbench > .ft-note, .is-workbench > .ft-fail { margin: 0.6rem 1.125rem; }
.ledger-row.is-picked { background: var(--color-surface-2); }
/* The design's row type: mono id, body-size title, status as a tinted pill.
   The icon stays in the accessibility tree (the pill text is aria-hidden) but
   not on screen: icon plus pill said the status twice. */
.is-workbench .ft-row .ledger-id {
    font-family: var(--font-mono); font-size: 12.5px; font-weight: 600; color: var(--color-fg-faint);
}
.is-workbench .ft-row .ft-name { font-size: 14px; }
.is-workbench .ft-row > [data-cell="state"] > .ts {
    position: absolute; width: 1px; height: 1px; overflow: hidden; clip-path: inset(50%);
}
.is-workbench .ft-row .ft-status {
    padding: 1px 8px; border-radius: 999px; font-size: 11.5px; font-weight: 500;
    background: var(--color-surface-2); color: var(--color-fg-muted);
}
.is-workbench .ft-row .ft-status[data-status="done"] { background: var(--color-emerald-50); color: var(--color-emerald-700); }
.is-workbench .ft-row .ft-status[data-status="running"] { background: var(--color-blue-100); color: var(--color-blue-700); }
.is-workbench .ft-row .ft-status[data-status="armed"] { background: var(--color-violet-50); color: var(--color-violet-700); }
.is-workbench .ft-row .ft-status[data-status="failed"] { background: var(--color-red-50); color: var(--color-red-700); }
.is-workbench .ft-row .ft-runs, .is-workbench .ft-row :deep(.fts-toggle) { font-size: 12px; color: var(--color-fg-muted); }
.is-workbench .ft-row [data-cell="relations"] .ledger-tag, .is-workbench .ft-waits { font-size: 12px; }
.ft-link { text-decoration: none; color: var(--color-fg); }
.ft-link:hover .ft-name { text-decoration: underline; }
.ft-link:focus-visible { outline: 2px solid var(--color-blue-500); }
.ft-name { font-size: 0.8125rem; }
.ft-runs { font-size: 11px; color: var(--color-fg-subtle); }
/* The kind is a qualifier of the status beside it, so it takes the ledger's
   quiet tag rather than a framed badge that outweighs the status itself. */
.ft-row :deep([data-testid="task-kind-chip"]) {
    border: 0; box-shadow: none; padding: 0.05rem 0.45rem;
    font-size: 10.5px; font-weight: 500; line-height: 1.5;
    background: var(--color-surface-2); color: var(--color-fg-muted);
}
/* FeatureTaskSessions renders a fragment, so the row's scope id never reaches
   its cell and the `> [data-cell]` rule above leaves it start-aligned under an
   end-aligned header. */
.ft-row > :deep([data-cell="sessions"]) { justify-self: end; }
/* The relations are qualifiers of the title, so they read as its caption
   line: plain text, one tone for an open defect, none for the rest. */
.ft-row [data-cell="relations"] { column-gap: 0.6rem; }
.ft-row [data-cell="relations"] .ledger-tag {
    background: none; padding: 0; font-size: 11px; color: var(--color-fg-subtle);
}
.ft-row [data-cell="relations"] .ledger-tag-amber { color: var(--color-warning-strong); }
.ft-waits { color: var(--color-fg-subtle); }
/* The amber `fixes #N` already says this row fixes an open defect; the row
   bar said it a second time, louder than the title. */
.ledger-row.ft-row[data-fix-open] { box-shadow: none; }
</style>

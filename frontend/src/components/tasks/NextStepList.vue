<script setup>
// The Tasks tab's default reading: the backlog grouped by what each task
// needs next — Ready to run, Running, Blocked, Failed, Ideas, then Done —
// every header counted by the server (`/api/tasks?group=next_step`). Each
// group pages on its own; Ideas opens on three, Done on five.
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import BulkRejected from './BulkRejected.vue'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'
import Icon from '../ui/Icon.vue'
import NextStepRow from './NextStepRow.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import RunAllReport from './RunAllReport.vue'
import TaskBulkBar from './TaskBulkBar.vue'
import TaskSheets from './TaskSheets.vue'
import { useConfirm } from '../../composables/useConfirm.js'
import { useFlash } from '../../composables/useFlash.js'
import { useProjects } from '../../composables/useProjects.js'
import { useTaskMutations } from '../../composables/useTasks.js'
import { useTaskSelection } from '../../composables/useTaskSelection.js'
import { useTaskShortcuts } from '../../composables/useTaskShortcuts.js'
import { useNextStep } from '../../composables/useTaskViews.js'
import { useTaskVerbs } from '../../composables/useTaskVerbs.js'
import { invalidatePipelineCounts } from '../../composables/usePipelineCounts.js'
import { taskTitle } from '../../utils/taskTitle.js'
import { nextStepGlyph } from '../../utils/taskMeta.js'
import { localStamp } from '../../utils/time.js'

const props = defineProps({
  params: { type: Object, required: true },
  // A next-step group key a link arrived at (`?group=failed`): opened and
  // scrolled to once its rows are in.
  anchor: { type: String, default: '' },
})
const emit = defineEmits(['count'])
const { t, te } = useI18n()

// The group copy is the server's (`lib/tasks/next_step.py::GROUP_COPY`),
// fixed per key; a key this locale lacks shows the server's text.
function groupText(group, part) {
  const key = `pipeline.next_step_list.group.${group.key}.${part}`
  return te(key) ? t(key) : group[part]
}

const params = computed(() => props.params)
const feed = useNextStep(params)
const { confirm } = useConfirm()
const { flash } = useFlash()
const collapsed = ref({})
const sheet = ref(null)
const runningAll = ref(false)
const runAllReport = ref(null)
const canWrite = api.getStoredUser()?.role !== 'viewer'
const selection = useTaskSelection()
const { bulk, bulkSchedule, bulkRemove } = useTaskMutations()
const { items: projects, ensure: ensureProjects } = useProjects()
const bulkRejected = ref([])

const groups = computed(() => (feed.body.value?.groups || []).filter(g => g.n > 0))
const empty = computed(() => feed.body.value && !feed.body.value.open)
const doneN = computed(() => feed.body.value?.groups.find(g => g.key === 'done')?.n || 0)

// The rows on screen: a collapsed group draws none of its own.
function shownIds() {
  return groups.value.filter(g => !collapsed.value[g.key])
    .flatMap(g => g.rows.map(r => r.id))
}

function groupSelection(group) {
  const n = group.rows.filter(r => selection.ids.value.has(r.id)).length
  return { all: n > 0 && n === group.rows.length, some: n > 0 && n < group.rows.length }
}

function toggleGroup(group) {
  const next = new Set(selection.ids.value)
  const all = groupSelection(group).all
  for (const row of group.rows) {
    if (all) next.delete(row.id)
    else next.add(row.id)
  }
  selection.ids.value = next
}

async function reload() {
  await feed.load()
  selection.retain(shownIds())
  const body = feed.body.value
  emit('count', body && !feed.error.value
    ? t('pipeline.next_step_list.count', { open: body.open, done: doneN.value }) : '')
}

async function afterWrite() {
  invalidatePipelineCounts()
  await reload()
}

const { refusals, busyId, act } = useTaskVerbs(afterWrite, {
  openSheet: (kind, task) => { sheet.value = { kind, task } },
})

function moreLabel(group) {
  if (group.key === 'ideas') return t('pipeline.next_step_list.more_ideas', { n: group.more })
  if (group.key === 'done') return t('pipeline.next_step_list.more_done', { n: group.more })
  return t('pipeline.next_step_list.more', { n: group.more })
}

async function runAll(group) {
  const ok = await confirm(t('pipeline.next_step_list.run_all_title'),
    t('pipeline.next_step_list.run_all_body', { n: group.n }, group.n))
  if (!ok) return
  runningAll.value = true
  runAllReport.value = null
  try {
    const ids = await feed.readyRows()
    const refused = []
    for (const { id, title } of ids) {
      // A batch honours each task's time gate; a single Run overrides it.
      const result = await api.post(`/tasks/${id}/run`, { respect_schedule: true })
      if (result.ok === false) {
        const gated = result.body?.waiting_schedule
        refused.push({ id, title,
                       message: gated
                         ? t('pipeline.next_step_list.waiting_schedule', { at: localStamp(result.body.next_fire_at) })
                         : (result.msg || t('pipeline.next_step_list.run_refused')),
                       blocking: result.body?.blocking || [] })
      }
    }
    runAllReport.value = { started: ids.length - refused.length, refused }
    flash(refused.length
      ? t('pipeline.next_step_list.started_refused', { started: ids.length - refused.length, refused: refused.length })
      : t('pipeline.next_step_list.runs_started', { n: ids.length }, ids.length), refused.length ? 'error' : undefined)
  } finally {
    runningAll.value = false
    await afterWrite()
  }
}

function titleOf(id) {
  for (const group of feed.body.value?.groups || []) {
    const row = group.rows.find(r => r.id === id)
    if (row) return taskTitle(row)
  }
  return ''
}

function nameRejected(result) {
  bulkRejected.value = (result.rejected || []).map(r => ({ ...r, title: titleOf(r.id) }))
}

async function scheduleBulk(schedule) {
  const result = await bulkSchedule([...selection.ids.value], schedule)
  if (!result) return
  nameRejected(result)
  selection.clear()
  await afterWrite()
}

async function applyBulk(fields) {
  const result = await bulk([...selection.ids.value], fields)
  if (!result) return
  nameRejected(result)
  selection.clear()
  await afterWrite()
}

async function deleteSelected() {
  const ids = [...selection.ids.value]
  const names = ids.map(id => t('pipeline.task_verbs.task_name', { id, title: titleOf(id) }))
    .join(t('pipeline.task_meta.list_separator'))
  const ok = await confirm(t('pipeline.next_step_list.delete_title'),
    t('pipeline.next_step_list.delete_body', { names }), true)
  if (!ok) return
  const result = await bulkRemove(ids)
  if (!result) return
  nameRejected(result)
  selection.clear()
  await afterWrite()
}

function toggle(key) {
  collapsed.value = { ...collapsed.value, [key]: !collapsed.value[key] }
  selection.retain(shownIds())
}

useTaskShortcuts({ Escape: () => selection.clear() })

async function sheetDone() {
  sheet.value = null
  await afterWrite()
}

watch(() => JSON.stringify(props.params), () => {
  selection.clear()
  reload()
}, { immediate: true })
if (canWrite) ensureProjects()

// Once per arrival: a later reload must not yank the reader back to it.
let anchored = ''
watch(() => [props.anchor, groups.value.map(g => g.key).join()], async ([key]) => {
  if (!key) { anchored = ''; return }
  if (anchored === key || !groups.value.some(g => g.key === key)) return
  anchored = key
  collapsed.value = { ...collapsed.value, [key]: false }
  await nextTick()
  document.querySelector(`[data-testid="next-step-group-${key}"]`)
    ?.scrollIntoView({ block: 'start' })
}, { immediate: true })

defineExpose({ reload })
</script>

<template>
  <div class="nsl" data-testid="next-step-list">
    <TaskBulkBar
      v-if="selection.count.value"
      class="nsl-bar"
      :count="selection.count.value"
      :projects="projects"
      :restorable="false"
      @clear="selection.clear()"
      @archive="applyBulk({ status: 'archived' })"
      @delete="deleteSelected"
      @priority="v => applyBulk({ priority: v })"
      @schedule="scheduleBulk"
      @project="v => applyBulk({ project_id: v === 'none' ? null : Number(v) })"
      @feature="id => applyBulk({ feature_id: id })"
    />
    <BulkRejected v-if="bulkRejected.length" :rows="bulkRejected" @dismiss="bulkRejected = []" />
    <p v-if="feed.error.value" class="nsl-note" role="alert" data-testid="next-step-error">
      {{ t('pipeline.next_step_list.read_failed', { error: feed.error.value }) }}
      <Button variant="link" size="sm" @click="reload">{{ t('common.actions.retry') }}</Button>
    </p>
    <p v-else-if="!feed.body.value" class="nsl-note">{{ t('pipeline.next_step_list.loading') }}</p>
    <p v-else-if="empty" class="nsl-note" data-testid="next-step-empty">
      <i18n-t keypath="pipeline.next_step_list.empty" scope="global">
        <template #key><kbd>c</kbd></template>
      </i18n-t>
    </p>

    <section
      v-for="group in groups"
      :key="group.key"
      class="nsl-group"
      :class="{ 'is-anchored': group.key === anchor }"
      :data-anchored="group.key === anchor ? 'true' : undefined"
      :data-testid="`next-step-group-${group.key}`"
    >
      <header class="nsl-head" data-pl-part="group-head" :data-pl-group="group.key">
        <Checkbox
          v-if="canWrite && !collapsed[group.key] && group.rows.length"
          class="nsl-selectall"
          :model-value="groupSelection(group).all"
          :indeterminate="groupSelection(group).some"
          :aria-label="t('pipeline.next_step_list.select_all_aria', { label: groupText(group, 'label') })"
          :data-testid="`next-step-select-all-${group.key}`"
          @update:model-value="toggleGroup(group)"
        />
        <Button
          variant="ghost"
          size="sm"
          class="nsl-toggle"
          :aria-expanded="!collapsed[group.key]"
          :data-testid="`next-step-toggle-${group.key}`"
          @click="toggle(group.key)"
        >
          <Icon :name="collapsed[group.key] ? 'chevron-right' : 'chevron-down'" :size="14" />
          <PlGlyph :kind="nextStepGlyph(group.key)" :scale="2" />
          <span class="nsl-label" data-pl-part="group-label">{{ groupText(group, 'label') }}</span>
          <span class="nsl-n" data-pl-part="count" data-testid="next-step-n">{{ group.n }}</span>
        </Button>
        <span v-if="group.hint" class="nsl-hint">{{ groupText(group, 'hint') }}</span>
        <Button
          v-if="group.key === 'ready' && canWrite"
          variant="link"
          size="sm"
          class="nsl-bulk"
          data-pl-part="key--primary"
          :disabled="runningAll"
          data-testid="next-step-run-all"
          @click="runAll(group)"
        >{{ t('pipeline.next_step_list.run_all', { n: group.n }) }}</Button>
      </header>
      <RunAllReport
        v-if="group.key === 'ready' && runAllReport?.refused.length"
        :report="runAllReport"
        @dismiss="runAllReport = null"
      />
      <template v-if="!collapsed[group.key]">
        <ul class="nsl-rows" data-pl-part="group-rows">
          <NextStepRow
            v-for="task in group.rows"
            :key="task.id"
            :task="task"
            :busy="busyId === task.id || runningAll"
            :refusal="refusals[task.id] || null"
            :can-write="canWrite"
            :selected="selection.ids.value.has(task.id)"
            @verb="act"
            @select="selection.toggle"
          />
        </ul>
        <Button
          v-if="group.more > 0"
          variant="ghost"
          size="sm"
          class="nsl-more"
          data-pl-part="more"
          :data-testid="`next-step-more-${group.key}`"
          @click="feed.more(group.key)"
        >{{ moreLabel(group) }}</Button>
      </template>
    </section>

    <TaskSheets :sheet="sheet" @close="sheet = null" @done="sheetDone" />
  </div>
</template>

<style scoped>
[data-theme="dark"] .nsl { padding: 0.25rem 1rem 0.5rem; border-radius: var(--radius-xl); background: var(--color-slate-50); }
.nsl-bar { position: sticky; top: 0; z-index: 2; }
.nsl-note {
    padding: 1.25rem 0;
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
}
.nsl-group { scroll-margin-top: 0.5rem; }
.nsl-group.is-anchored .nsl-label { color: var(--color-primary); }
.nsl-head {
    display: flex;
    align-items: center;
    gap: 0.625rem;
    padding: 0.625rem 0 0.25rem;
}
.nsl-selectall { flex-shrink: 0; }
.nsl .nsl-selectall + .nsl-toggle { margin-left: -0.375rem; }
.nsl .nsl-toggle {
    gap: 0.625rem;
    margin-left: -0.5rem;
    padding-inline: 0.5rem;
    color: var(--color-fg);
}
.nsl-label { font-size: 0.8125rem; font-weight: 600; }
.nsl-n {
    font-size: 0.75rem;
    color: var(--color-fg-subtle);
    font-variant-numeric: tabular-nums;
}
.nsl-hint {
    overflow: hidden;
    font-size: 0.75rem;
    color: var(--color-fg-subtle);
    text-overflow: ellipsis;
    white-space: nowrap;
}
.nsl .nsl-bulk {
    margin-left: auto;
    padding-inline: 0;
    font-size: 0.75rem;
    font-weight: 500;
}
.nsl-rows {
    margin: 0;
    padding: 0;
    list-style: none;
}
.nsl .nsl-more {
    width: 100%;
    justify-content: flex-start;
    padding-left: 3rem;
    font-size: 0.75rem;
    font-weight: 400;
    color: var(--color-fg-subtle);
    border-top: 1px solid var(--color-border-subtle);
    border-radius: 0;
}

@media (max-width: 767px) {
    .nsl-hint { display: none; }
    .nsl .nsl-bulk,
    .nsl .nsl-toggle { min-height: 2.75rem; }
    .nsl .nsl-bulk { font-size: 0.8125rem; font-weight: 600; }
    .nsl .nsl-more { min-height: 2.75rem; padding-left: 0; }
}
</style>

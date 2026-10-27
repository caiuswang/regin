<script setup>
// "Run next" (1a / 2a): armed tasks, dependency-clear first. A row shows the
// one action it needs — Run, or a link to the task it waits on, dimmed. A
// refused Run stays beside its row, its blocking tasks linked.
// The card opens with "Running now" while any agent is working and closes
// with "Done recently" once anything in scope finished this week. Mobile shows
// the same blocks and rows as desktop; `compact` only changes row density.
import { computed, onMounted, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { finishedHolders, slotsFull, useRunSlots } from '../../composables/useRunSlots.js'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import RunningNow from './RunningNow.vue'
import TaskRefusal from '../tasks/TaskRefusal.vue'
import { useTaskVerbs } from '../../composables/useTaskVerbs.js'
import { runNextSub } from '../../utils/pipelineFormat'
import { taskTitle } from '../../utils/taskTitle.js'

const props = defineProps({
  runNext: { type: Object, required: true },
  running: { type: Object, default: null },
  recentlyDone: { type: Object, default: null },
  compact: { type: Boolean, default: false },
  tasksTo: { type: Object, required: true },
})
const emit = defineEmits(['ran'])
const { t } = useI18n()

const canWrite = computed(() => api.getStoredUser()?.role !== 'viewer')
const { refusals, busyId, act, releaseTrace } = useTaskVerbs(async () => emit('ran'))

// Re-read whenever the overview hands down a new `running` — that is the
// pipeline event a run starting or settling already raised.
const { slots, load: loadSlots } = useRunSlots()
onMounted(loadSlots)
watch(() => props.running, loadSlots)
function slotClosed(traceId) {
  releaseTrace(traceId)
  loadSlots()
}
const showRunning = computed(() => !!props.running?.total || finishedHolders(slots.value).length > 0)

// "Run next" is the Ready group of the next-step list; with nothing armed, the
// ideas waiting to be armed are the place to go.
const groupTo = group => ({ path: props.tasksTo.path,
                            query: { ...props.tasksTo.query, view: 'list', group } })

// The feature half of the second line is its own link, so it is not folded
// into the text `runNextSub` prints. Without fixed defects that text would be
// its "No feature" placeholder, which this panel words itself.
const subOf = row => (row.fixes_defects?.length ? runNextSub({ ...row, feature_id: null }) : '')

const stepOf = row => (row.step
  ? ` · ${t('pipeline.run_next_panel.step', { n: row.step.n, total: row.step.of })}` : '')

const doneSub = row => (row.feature_id
  ? `#${row.feature_id} ${row.feature_title || ''}${stepOf(row)}`
  : t('pipeline.run_next_panel.no_feature'))

// The first row is the one to run when its dependencies are clear; a theme
// may lift it into an "up next" hero with the panel's one primary key.
const isHero = (row, i) => i === 0 && row.action.kind === 'run'
</script>

<template>
  <section class="pl-panel rn" data-pl-part="panel" data-testid="run-next" aria-labelledby="rn-title">
    <RunningNow
      v-if="showRunning" :running="running || { total: 0, rows: [] }" :slots="slots" :compact="compact"
      @stopped="emit('ran')" @closed="slotClosed"
    />
    <header class="pl-panel__head" data-pl-part="panel-head" :class="{ 'rn-head--after': showRunning }">
      <h2 id="rn-title" class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.run_next_panel.title') }}</h2>
      <span class="pl-panel__sub" data-pl-part="panel-meta" data-pl-label="ready" data-testid="run-next-count">{{ runNext.ready }}</span>
      <router-link
        v-if="runNext.blocked" :to="groupTo('blocked')"
        class="pl-panel__sub rn-link focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="panel-meta"
        data-testid="run-next-blocked"
      >{{ t('pipeline.run_next_panel.blocked', { n: runNext.blocked }) }}</router-link>
      <router-link :to="groupTo('ready')" class="pl-panel__link focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="panel-link"
                   data-testid="run-next-all"
      >{{ t('pipeline.run_next_panel.all') }}</router-link>
    </header>
    <i18n-t
      v-if="!runNext.rows.length" keypath="pipeline.run_next_panel.empty" tag="p" scope="global"
      class="pl-panel__empty" data-pl-part="panel-empty" data-testid="run-next-empty"
    >
      <template #link>
        <router-link :to="groupTo('ideas')" class="rn-link" data-testid="run-next-ideas">{{ t('pipeline.run_next_panel.arm_idea') }}</router-link>
      </template>
    </i18n-t>
    <ul v-else class="rn-rows">
      <li
        v-for="(row, i) in runNext.rows"
        :key="row.id"
        class="rn-row"
        data-pl-part="row"
        :data-pl-hero="isHero(row, i) || undefined"
        :class="{ 'is-waiting': row.action.kind === 'wait' }"
        :data-testid="`run-next-row-${row.id}`"
      >
        <span v-if="!compact" class="rn-id" data-pl-part="row-id">#{{ row.id }}</span>
        <span class="rn-main">
          <router-link :to="`/tasks/${row.id}`" class="rn-title focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="row-title">
            {{ taskTitle(row) }}
          </router-link>
          <span class="rn-sub">
            {{ compact ? `#${row.id} · ` : '' }}{{ subOf(row) }}<template v-if="row.feature_id">{{ subOf(row) ? ' · ' : '' }}<router-link
              :to="`/features/${row.feature_id}`"
              class="rn-link"
              :data-testid="`run-next-feature-${row.id}`"
            >#{{ row.feature_id }} {{ row.feature_title || '' }}</router-link>{{ stepOf(row) }}</template>
            <template v-else-if="!subOf(row)">{{ t('pipeline.run_next_panel.no_feature') }}</template>
          </span>
        </span>
        <router-link
          v-if="row.action.kind === 'wait'" :to="`/tasks/${row.action.on}`"
          class="rn-wait focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="wait" :data-testid="`run-next-wait-${row.id}`"
        >
          <Icon name="dependency-tree" :size="12" />
          {{ row.action.on_status === 'running'
            ? t('pipeline.run_next_panel.waits_on_running', { id: row.action.on })
            : t('pipeline.run_next_panel.waits_on', { id: row.action.on }) }}
        </router-link>
        <Button
          v-else-if="canWrite"
          size="sm"
          variant="secondary"
          class="rn-run"
          :class="{ 'rn-run--compact': compact }"
          :data-pl-part="isHero(row, i) ? 'key--primary' : 'key'"
          :disabled="busyId === row.id || slotsFull(refusals[row.id])"
          :aria-label="t('pipeline.run_next_panel.run_aria', { id: row.id })"
          :data-testid="`run-next-run-${row.id}`"
          @click="act('run', row)"
        >
          <Icon name="play" :size="11" /><span v-if="!compact">{{ t('pipeline.run_next_panel.run') }}</span>
        </Button>
        <TaskRefusal
          v-if="refusals[row.id]" class="rn-refusal" :refusal="refusals[row.id]"
          @released="loadSlots"
          :data-testid="`run-next-refusal-${row.id}`"
        />
      </li>
    </ul>
    <template v-if="recentlyDone?.rows.length">
      <header class="pl-panel__head rn-head--after" data-pl-part="panel-head" data-testid="run-next-done">
        <h3 class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.run_next_panel.done_title') }}</h3>
        <span class="pl-panel__sub" data-pl-part="panel-meta" data-testid="run-next-done-week">{{ t('pipeline.run_next_panel.done_week', { n: recentlyDone.week }) }}</span>
        <router-link :to="groupTo('done')" class="pl-panel__link focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="panel-link"
                     data-testid="run-next-done-all"
        >{{ t('pipeline.run_next_panel.done_all') }}</router-link>
      </header>
      <ul class="rn-rows">
        <li
          v-for="row in recentlyDone.rows"
          :key="row.id"
          class="rn-row"
          data-pl-part="row"
          :data-testid="`run-next-done-row-${row.id}`"
        >
          <span v-if="!compact" class="rn-id" data-pl-part="row-id">#{{ row.id }}</span>
          <span class="rn-main">
            <router-link :to="`/tasks/${row.id}`" class="rn-title focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="row-title">
              {{ taskTitle(row) }}
            </router-link>
            <span class="rn-sub">{{ compact ? `#${row.id} · ` : '' }}{{ doneSub(row) }}</span>
          </span>
        </li>
      </ul>
    </template>
  </section>
</template>

<style scoped>
.rn-rows { display: flex; flex-direction: column; }
.rn-head--after { border-top: 1px solid var(--color-border-subtle); }
.rn-row {
    display: flex; align-items: center; gap: 0.6rem; min-width: 0;
    padding: 0.6rem 1.1rem; border-top: 1px solid var(--color-border-subtle);
}
.rn-row { flex-wrap: wrap; }
.rn-row.is-waiting { opacity: 0.55; }
.rn-row .rn-refusal { flex: 1 0 100%; margin-top: 0; }
.rn-wait:hover { color: var(--color-fg); text-decoration: underline; }
.rn-id { min-width: 2.25rem; font-size: 12px; color: var(--color-fg-faint); font-variant-numeric: tabular-nums; flex: none; }
.rn-main { flex: 1; min-width: 0; display: flex; flex-direction: column; text-decoration: none; }
.rn-title { font-size: 13.5px; font-weight: 500; color: var(--color-fg); text-decoration: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rn-sub { font-size: 11.5px; color: var(--color-fg-muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.rn-title:hover { text-decoration: underline; }
.rn-link { color: inherit; text-decoration: underline; text-decoration-color: var(--color-border-strong); }
.rn-link:hover { color: var(--color-fg); }
.rn-wait { display: inline-flex; align-items: center; gap: 0.3rem; flex: none; font-size: 12px; color: var(--color-fg-muted); }
.rn-row .rn-run {
    flex: none; gap: 0.3rem; color: var(--color-primary);
    background: var(--color-surface); border-color: var(--color-border);
}
.rn-row .rn-run--compact { width: 44px; height: 44px; }
</style>

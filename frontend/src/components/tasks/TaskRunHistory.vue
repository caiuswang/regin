<script setup>
// One task's attempts. `status` and `live` are shown as two separate facts,
// because they answer different questions: the row records what the attempt
// claimed, and `live` is the server's merged answer about whether anything is
// still behind it.
//
// Each attempt links to /trace/sessions/<trace_id> — the mounted trace route.
import { computed, onMounted, watch, nextTick } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import Badge from '../Badge.vue'
import Dialog from '../ui/Dialog.vue'
import { useTaskRuns } from '../../composables/useTaskRuns.js'
import { localStamp, utcTitle } from '../../utils/time.js'
import { taskTitle } from '../../utils/taskTitle.js'
import { agentLabel, skillLabel } from '../../utils/runParams.js'

const props = defineProps({
  task: { type: Object, required: true },
})
const emit = defineEmits(['close'])
const i18n = useI18n()
const { t } = i18n

const { runs, fires, loading, error, load } = useTaskRuns()
const route = useRoute()
watch([loading, () => route.hash], async () => {
  if (loading.value || !route.hash.startsWith('#run-')) return
  await nextTick()
  const target = document.getElementById(route.hash.slice(1))
  target?.scrollIntoView({ block: 'center' })
  target?.focus()
})

const VIA = {
  schedule: 'pipeline.task_run_history.via.schedule',
  dependency: 'pipeline.task_run_history.via.dependency',
  arm: 'pipeline.task_run_history.via.arm',
}
const OUTCOME = {
  skipped_live: 'pipeline.task_run_history.outcome.skipped_live',
  skipped_blocked: 'pipeline.task_run_history.outcome.skipped_blocked',
  refused: 'pipeline.task_run_history.outcome.refused',
}
const keyed = (table, value) => (table[value] ? t(table[value]) : value)
const fireByRun = computed(() => new Map(
  fires.value.filter(f => f.run_id).map(f => [f.run_id, f])))
const unlaunched = computed(() => fires.value.filter(f => f.outcome !== 'started'))

const OPEN = ['starting', 'running']
const RUN_COLOR = { done: 'green', failed: 'red', running: 'purple', starting: 'yellow' }

function runColor(status) {
  return RUN_COLOR[status] || 'gray'
}

// What this attempt was launched with, so a settled row still says which
// model ran it.
function spentLabel(run) {
  const p = run.params || {}
  return [agentLabel(p, t('pipeline.task_detail_view.next.default')), p.effort, skillLabel(p)]
    .filter(Boolean).join(' · ')
}

function liveLabel(run) {
  if (run.live) return { color: 'green', label: t('pipeline.task_run_history.live') }
  if (OPEN.includes(run.status)) return { color: 'red', label: t('pipeline.task_run_history.not_live') }
  return null
}

onMounted(() => load(props.task.id))
</script>

<template>
  <Dialog
    data-pl-part="dialog"
    :open="true"
    :title="t('pipeline.task_run_history.title')"
    :description="taskTitle(task)"
    @update:open="v => !v && emit('close')"
  >
    <div v-if="loading" class="task-runs-note">{{ t('pipeline.task_run_history.loading') }}</div>
    <div v-else-if="error" class="live-launch-warn" data-testid="task-runs-error">
      {{ error }}
    </div>
    <div v-else-if="!runs.length" class="task-runs-note" data-testid="task-runs-empty">
      {{ t('pipeline.task_run_history.empty') }}
    </div>
    <ul v-else class="task-runs" data-testid="task-runs">
      <li v-for="run in runs" :id="`run-${run.id}`" tabindex="-1" :key="run.id" class="task-run">
        <div class="task-run-head">
          <span class="task-run-attempt">{{ t('pipeline.task_run_history.attempt', { n: run.attempt }) }}</span>
          <Badge :color="runColor(run.status)" :label="enumLabel(i18n, 'run_status', run.status)" />
          <Badge
            v-if="liveLabel(run)"
            :color="liveLabel(run).color"
            :label="liveLabel(run).label"
          />
        </div>
        <i18n-t
          v-if="fireByRun.get(run.id)"
          keypath="pipeline.task_run_history.scheduled_via"
          tag="div"
          class="task-run-sched"
          scope="global"
          :data-testid="`task-run-scheduled-${run.attempt}`"
        >
          <template #when>
            <span :title="utcTitle(fireByRun.get(run.id).slot_at)">{{ localStamp(fireByRun.get(run.id).slot_at) }}</span>
          </template>
          <template #via>{{ keyed(VIA, fireByRun.get(run.id).via) }}</template>
        </i18n-t>
        <div class="task-run-facts">
          <span :title="utcTitle(run.started_at)">{{ localStamp(run.started_at) }}</span>
          <span v-if="run.ended_at" :title="utcTitle(run.ended_at)">→ {{ localStamp(run.ended_at) }}</span>
        </div>
        <div class="task-run-spent" :data-testid="`task-run-params-${run.attempt}`">{{ spentLabel(run) }}</div>
        <p v-if="run.exit_reason" class="task-run-reason">{{ run.exit_reason }}</p>
        <RouterLink
          v-if="run.trace_id"
          class="task-run-link"
          :to="`/trace/sessions/${run.trace_id}`"
          :data-testid="`task-run-trace-${run.attempt}`"
        >{{ t('pipeline.task_run_history.open_trace') }}</RouterLink>
        <span v-else class="task-run-notrace" :data-testid="`task-run-notrace-${run.attempt}`">
          {{ t('pipeline.task_run_history.no_trace') }}
        </span>
      </li>
    </ul>
    <ul v-if="!loading && unlaunched.length" class="task-runs task-fires" data-testid="task-fires">
      <li v-for="fire in unlaunched" :key="fire.id" class="task-run">
        <div class="task-run-head">
          <span class="task-run-attempt">{{ t('pipeline.task_run_history.scheduled', { when: localStamp(fire.slot_at) }) }}</span>
          <Badge :color="fire.outcome === 'refused' ? 'red' : 'gray'" :label="keyed(OUTCOME, fire.outcome)" />
        </div>
        <p v-if="fire.reason" class="task-run-reason">{{ fire.reason }}</p>
      </li>
    </ul>
  </Dialog>
</template>

<style scoped>
.task-runs-note {
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
}
.task-runs {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    max-height: 24rem;
    overflow-y: auto;
    list-style: none;
    padding: 0;
    margin: 0;
}
.task-run {
    padding: 0.625rem 0.75rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    background: var(--color-surface-2);
    min-width: 0;
}
.task-run-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.375rem;
}
.task-run-attempt {
    font-size: 0.8125rem;
    font-weight: 600;
    color: var(--color-fg);
}
.task-run-facts {
    display: flex;
    flex-wrap: wrap;
    gap: 0.5rem;
    margin-top: 0.25rem;
    font-size: 0.6875rem;
    color: var(--color-fg-faint);
    font-variant-numeric: tabular-nums;
}
.task-run-spent {
    margin-top: 0.25rem;
    font-size: 0.75rem;
    color: var(--color-fg-muted);
    overflow-wrap: anywhere;
}
.task-run-reason {
    margin-top: 0.25rem;
    font-size: 0.75rem;
    color: var(--color-fg-muted);
    overflow-wrap: anywhere;
}
.task-run-sched {
    margin-top: 0.25rem;
    font-size: 0.75rem;
    color: var(--color-fg-muted);
}
.task-fires { margin-top: 0.75rem; }
.task-run-link {
    display: inline-block;
    margin-top: 0.375rem;
    font-size: 0.75rem;
    color: var(--color-primary);
    text-decoration: underline;
}
.task-run-notrace {
    display: inline-block;
    margin-top: 0.375rem;
    font-size: 0.75rem;
    color: var(--color-fg-faint);
}
</style>

<script setup>
// When this task starts: once at a moment, on a repeat, or only inside a
// daily time window. Saved through the server, whose scheduler thread is the
// only thing that fires on time. A schedule starts the task's armed attempt,
// so an unarmed task is sent to the arm sheet as part of saving.
//
// Three states: Empty (one line and "Set schedule"), Summary (what is saved,
// read as a sentence) and Editing (the form, in a sheet). The form is never
// drawn under a saved schedule — the summary is what a reader came for.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import DropdownMenu from '../ui/DropdownMenu.vue'
import Icon from '../ui/Icon.vue'
import TaskScheduleEditor from './TaskScheduleEditor.vue'
import { localStamp, utcTitle } from '../../utils/time.js'
import { describe, untilLabel } from '../../utils/taskSchedule.js'
import { useConfirm } from '../../composables/useConfirm.js'

const props = defineProps({
  task: { type: Object, required: true },
  armed: { type: Object, default: null },
  canWrite: { type: Boolean, default: true },
})
const emit = defineEmits(['changed', 'arm'])
const { t } = useI18n()
const { confirm } = useConfirm()

const saved = ref(null)
const editing = ref(false)
const saveError = ref('')
const busy = ref(false)
// A repeat cannot be saved before the task has launch settings; the body is
// held here and re-sent once the arm sheet hands them back.
const pending = ref(null)

const needsArm = computed(() => !props.armed && props.task.status !== 'running')
const isGate = computed(() => saved.value && saved.value.kind !== 'cron')
const gateState = computed(() => {
  if (!isGate.value || !saved.value.enabled) return ''
  if (saved.value.kind === 'at') return saved.value.gate_open ? t('pipeline.task_schedule_card.gate_reached') : ''
  return saved.value.gate_open ? t('pipeline.task_schedule_card.gate_open') : t('pipeline.task_schedule_card.gate_closed')
})

const menu = computed(() => (saved.value ? [
  {
    label: saved.value.enabled ? t('pipeline.task_schedule_card.pause') : t('pipeline.task_schedule_card.resume'),
    testid: 'task-schedule-toggle',
    onSelect: () => toggle(!saved.value.enabled),
  },
  { label: t('common.actions.remove'), danger: true, testid: 'task-schedule-clear', onSelect: clear },
] : []))

async function load() {
  try {
    saved.value = await api.get(`/tasks/${props.task.id}/schedule`)
  } catch (e) {
    if (e.status !== 404) saveError.value = e.message
    saved.value = null
  }
}

async function write(request) {
  busy.value = true
  const result = await request
  busy.value = false
  saveError.value = result?.ok === false ? result.msg : ''
  if (result?.ok === false) return false
  await load()
  emit('changed')
  return true
}

function edit() {
  saveError.value = ''
  editing.value = true
}

async function submit({ mode, body }) {
  busy.value = true
  const result = await api.put(`/tasks/${props.task.id}/schedule`, body)
  if (result?.ok === false && mode === 'repeat' && needsArm.value) {
    busy.value = false
    pending.value = body
    editing.value = false
    emit('arm')
    return
  }
  if (!await write(Promise.resolve(result))) return
  editing.value = false
  if (needsArm.value) emit('arm')
}

function toggle(on) {
  return write(api.put(`/tasks/${props.task.id}/schedule`, { enabled: on }))
}

async function clear() {
  const ok = await confirm(
    t('pipeline.task_schedule_card.remove_title'), t('pipeline.task_schedule_card.remove_body'), true)
  if (ok) await write(api.del(`/tasks/${props.task.id}/schedule`))
}

watch(() => props.armed, async (now) => {
  if (!now || !pending.value) return
  const body = pending.value
  pending.value = null
  await write(api.put(`/tasks/${props.task.id}/schedule`, body))
})
onMounted(load)
</script>

<template>
  <Card data-testid="task-schedule" :data-state="editing ? 'editing' : saved ? 'summary' : 'empty'">
    <div class="tsk-head">
      <h2 class="card-header">{{ t('pipeline.task_schedule_card.header') }}</h2>
      <div v-if="canWrite && saved" class="tsk-head-actions">
        <Button variant="ghost" size="sm" :disabled="busy" data-testid="task-schedule-edit" @click="edit">
          {{ t('pipeline.task_schedule_card.edit') }}
        </Button>
        <DropdownMenu :items="menu">
          <template #trigger>
            <Button
              variant="ghost" size="sm" :disabled="busy"
              :aria-label="t('pipeline.task_schedule_card.more_aria')" data-testid="task-schedule-menu"
            >
              <Icon name="more-horizontal" :size="14" />
            </Button>
          </template>
        </DropdownMenu>
      </div>
    </div>

    <div v-if="saved" class="tsk-state" data-testid="task-schedule-state">
      <span :class="{ 'tsk-off': !saved.enabled }">{{ describe(saved, localStamp) }}</span>
      <span v-if="!saved.enabled" class="tsk-pill" data-testid="task-schedule-paused">{{ t('pipeline.task_schedule_card.paused') }}</span>
      <span v-else-if="saved.next_fire_at" class="tsk-next" data-testid="task-schedule-next">
        {{ t('pipeline.task_schedule_card.next') }} <span :title="utcTitle(saved.next_fire_at)">{{ localStamp(saved.next_fire_at) }}</span>
        · {{ untilLabel(saved.next_fire_at) }}
      </span>
      <span v-if="gateState" class="tsk-next">· {{ gateState }}</span>
    </div>
    <div v-else class="tsk-empty" data-testid="task-schedule-empty">
      <span>{{ t('pipeline.task_schedule_card.none') }}</span>
      <Button v-if="canWrite" variant="secondary" size="sm" :disabled="busy" data-testid="task-schedule-set" @click="edit">
        {{ t('pipeline.task_schedule_card.set') }}
      </Button>
    </div>

    <p v-if="saved && saved.enabled && isGate && needsArm" class="tsk-hint" data-testid="task-schedule-arm-hint">
      {{ t('pipeline.task_schedule_card.arm_hint') }}
      <Button variant="ghost" size="sm" @click="emit('arm')">{{ t('pipeline.task_schedule_card.choose_launch') }}</Button>
    </p>
    <p v-if="pending" class="tsk-hint">{{ t('pipeline.task_schedule_card.awaiting_arm') }}</p>
    <p v-if="saveError && !editing" class="tsk-error" role="alert" data-testid="task-schedule-card-error">{{ saveError }}</p>

    <TaskScheduleEditor
      v-if="editing" :saved="saved" :busy="busy" :error="saveError"
      @save="submit" @cancel="editing = false"
    />
  </Card>
</template>

<style scoped>
.tsk-head { display: flex; align-items: baseline; justify-content: space-between; gap: 0.5rem; }
.tsk-head-actions { display: flex; align-items: center; gap: 0.125rem; }
.tsk-state {
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    gap: 0.375rem;
    font-size: 0.8125rem;
    color: var(--color-fg);
}
.tsk-empty {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    font-size: 0.8125rem;
    color: var(--color-fg-subtle);
}
.tsk-next { color: var(--color-fg-muted); font-variant-numeric: tabular-nums; }
.tsk-pill {
    padding: 0 0.375rem;
    font-size: 0.6875rem;
    color: var(--color-fg-subtle);
    background: var(--color-surface-2);
    border-radius: var(--radius-sm);
}
.tsk-hint {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem 0.5rem;
    font-size: 0.8125rem;
    color: var(--color-warning-strong);
    margin-top: 0.625rem;
}
.tsk-off { color: var(--color-fg-faint); }
.tsk-error { margin-top: 0.5rem; font-size: 0.75rem; color: var(--color-danger); }
</style>

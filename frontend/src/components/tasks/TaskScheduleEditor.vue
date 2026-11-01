<script setup>
// The schedule form, in a sheet. Mounted fresh on every open with a draft
// seeded from what is saved, so Cancel discards by unmounting — nothing here
// writes; Save hands the body to the card, which owns the PUT and its outcome.
import { computed, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import TaskScheduleRepeat from './TaskScheduleRepeat.vue'
import { localStamp, utcTitle } from '../../utils/time.js'
import {
  MODES, NIGHT_WINDOW, draftFrom, oncePresets, scheduleBody, timeZones,
} from '../../utils/taskSchedule.js'

const props = defineProps({
  saved: { type: Object, default: null },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['save', 'cancel'])
const { t } = useI18n()

const draft = ref(draftFrom(props.saved))
const upcoming = ref([])
const previewError = ref('')

const presets = oncePresets()
const zones = computed(() => timeZones(draft.value.tz))
const incomplete = computed(() => (draft.value.mode === 'once' && !(draft.value.date && draft.value.time))
  || (draft.value.mode === 'repeat' && draft.value.freq === 'weekly' && !draft.value.days.length))
const upcomingLabel = computed(() => t(`pipeline.task_schedule_card.upcoming.${draft.value.mode}`))
const shown = computed(() => (draft.value.mode === 'once' ? upcoming.value.slice(0, 1) : upcoming.value))

async function preview() {
  if (incomplete.value) {
    upcoming.value = []
    previewError.value = ''
    return
  }
  const result = await api.post('/tasks/schedule/preview', scheduleBody(draft.value))
  previewError.value = result.ok === false ? result.msg : ''
  upcoming.value = result.ok === false ? [] : result.upcoming
}

function patch(fields) { Object.assign(draft.value, fields) }

function save() { emit('save', { mode: draft.value.mode, body: scheduleBody(draft.value) }) }

watch(draft, preview, { deep: true })
onMounted(preview)
</script>

<template>
  <Dialog
    :open="true"
    :title="saved ? t('pipeline.task_schedule_card.edit_title') : t('pipeline.task_schedule_card.set_title')"
    data-testid="task-schedule-editor"
    data-pl-part="dialog"
    @update:open="v => !v && emit('cancel')"
  >
    <fieldset class="tsk-form" :disabled="busy">
      <div class="segmented tsk-modes" role="group" :aria-label="t('pipeline.task_schedule_card.type_aria')">
        <Button
          v-for="m in MODES" :key="m.value" variant="ghost" size="sm"
          class="segmented-item" :class="{ 'is-active': draft.mode === m.value }" data-pl-part="key"
          :aria-pressed="draft.mode === m.value" :data-testid="`task-schedule-mode-${m.value}`"
          @click="draft.mode = m.value"
        >{{ t(`pipeline.task_schedule.mode.${m.value}`) }}</Button>
      </div>

      <template v-if="draft.mode === 'once'">
        <div class="tsk-row">
          <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_card.start_at') }}</span>
          <Input v-model="draft.date" type="date" class="tsk-date" data-pl-part="input" :aria-label="t('pipeline.task_schedule_card.date_aria')" data-testid="task-schedule-date" />
          <Input v-model="draft.time" type="time" class="tsk-time" data-pl-part="input" :aria-label="t('pipeline.task_schedule_card.time_aria')" data-testid="task-schedule-time" />
        </div>
        <div class="tsk-row">
          <span class="tsk-field" data-pl-part="field-label" />
          <Button v-for="p in presets" :key="p.label" variant="ghost" size="sm" data-pl-part="key" @click="patch({ date: p.date, time: p.time })">
            {{ p.label }}
          </Button>
        </div>
      </template>

      <TaskScheduleRepeat v-else-if="draft.mode === 'repeat'" :draft="draft" @update="patch" />

      <template v-else>
        <div class="tsk-row">
          <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_card.between') }}</span>
          <Input v-model="draft.window_start" type="time" class="tsk-time" data-pl-part="input" :aria-label="t('pipeline.task_schedule_card.window_start_aria')" data-testid="task-schedule-start" />
          <span>{{ t('pipeline.task_schedule_card.and') }}</span>
          <Input v-model="draft.window_end" type="time" class="tsk-time" data-pl-part="input" :aria-label="t('pipeline.task_schedule_card.window_end_aria')" data-testid="task-schedule-end" />
          <Button variant="ghost" size="sm" data-pl-part="key" @click="patch({ window_start: NIGHT_WINDOW.window_start, window_end: NIGHT_WINDOW.window_end })">
            {{ t('pipeline.task_schedule_card.overnight') }}
          </Button>
        </div>
        <p class="tsk-note tsk-explain">
          {{ t('pipeline.task_schedule_card.window_explain') }}
        </p>
      </template>

      <label v-if="draft.mode !== 'once'" class="tsk-row">
        <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule.time_zone') }}</span>
        <Select v-model="draft.tz" :options="zones" :aria-label="t('pipeline.task_schedule.time_zone')" data-testid="task-schedule-tz" />
      </label>
    </fieldset>

    <p v-if="previewError" class="tsk-error" role="alert" data-testid="task-schedule-preview-error">{{ previewError }}</p>
    <div v-else-if="shown.length" class="tsk-upcoming" data-testid="task-schedule-upcoming">
      <span class="tsk-label">{{ upcomingLabel }}</span>
      <span v-for="when in shown" :key="when" :title="utcTitle(when)">{{ localStamp(when) }}</span>
    </div>
    <p v-if="error" class="tsk-error" role="alert" data-testid="task-schedule-error">{{ error }}</p>

    <template #footer>
      <Button variant="secondary" size="sm" :disabled="busy" data-pl-part="key" data-testid="task-schedule-cancel" @click="emit('cancel')">
        {{ t('common.actions.cancel') }}
      </Button>
      <Button
        variant="primary" size="sm" :disabled="busy || incomplete || !!previewError"
        data-pl-part="key--primary" data-testid="task-schedule-save" @click="save"
      >{{ saved ? t('pipeline.task_schedule_card.update') : t('pipeline.task_schedule_card.save') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.tsk-form { display: flex; flex-direction: column; gap: 0.625rem; border: 0; padding: 0; margin: 0; }
.tsk-modes { align-self: flex-start; }
.tsk-form :deep(.tsk-row) { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; font-size: 0.8125rem; color: var(--color-fg); }
.tsk-form :deep(.tsk-field) { min-width: 5rem; color: var(--color-fg-subtle); }
.tsk-form :deep(.tsk-note) { font-size: 0.75rem; color: var(--color-fg-subtle); }
.tsk-form :deep(.tsk-time) { width: 7.5rem; }
.tsk-explain { margin: 0; padding-left: 5.5rem; }
.tsk-date { width: 10rem; }
.tsk-upcoming {
    display: flex;
    flex-wrap: wrap;
    gap: 0.25rem 0.75rem;
    margin-top: 0.75rem;
    font-size: 0.75rem;
    color: var(--color-fg-muted);
    font-variant-numeric: tabular-nums;
}
.tsk-label { color: var(--color-fg-subtle); }
.tsk-error { margin-top: 0.5rem; font-size: 0.75rem; color: var(--color-danger); }
</style>

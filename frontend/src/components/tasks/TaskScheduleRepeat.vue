<script setup>
// The "Repeat" half of the schedule form: a frequency plus the one or two
// fields that frequency needs. Only Custom exposes a raw cron expression.
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { FREQUENCIES, WEEKDAYS } from '../../utils/taskSchedule.js'

const props = defineProps({
  draft: { type: Object, required: true },
})
const emit = defineEmits(['update'])
const { t } = useI18n()

const freqOptions = computed(() => FREQUENCIES.map(f => ({ value: f.value, label: t(`pipeline.task_schedule.freq.${f.value}`) })))

function toggleDay(day) {
  const days = props.draft.days.includes(day)
    ? props.draft.days.filter(d => d !== day)
    : [...props.draft.days, day]
  emit('update', { days })
}
</script>

<template>
  <div class="tsr">
    <label class="tsk-row">
      <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_repeat.repeats') }}</span>
      <Select
        :model-value="draft.freq" :options="freqOptions" :aria-label="t('pipeline.task_schedule_repeat.freq_aria')"
        data-testid="task-schedule-freq" @update:model-value="v => emit('update', { freq: v })"
      />
    </label>
    <div v-if="draft.freq === 'weekly'" class="tsk-row">
      <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_repeat.on') }}</span>
      <div class="tsr-days" role="group" :aria-label="t('pipeline.task_schedule_repeat.days_aria')">
        <Button
          v-for="d in WEEKDAYS" :key="d.value" size="sm"
          :variant="draft.days.includes(d.value) ? 'primary' : 'secondary'"
          :aria-pressed="draft.days.includes(d.value)" class="tsr-day" data-pl-part="key"
          @click="toggleDay(d.value)"
        >{{ t(`pipeline.task_schedule.weekday.${d.value}`) }}</Button>
      </div>
    </div>
    <label v-if="draft.freq === 'hourly'" class="tsk-row">
      <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_repeat.at_minute') }}</span>
      <Input
        :model-value="draft.minute" type="number" min="0" max="59" class="tsr-minute" data-pl-part="input"
        data-testid="task-schedule-minute" @update:model-value="v => emit('update', { minute: v })"
      />
      <span class="tsk-note">{{ t('pipeline.task_schedule_repeat.past_hour') }}</span>
    </label>
    <label v-else-if="draft.freq === 'custom'" class="tsk-row">
      <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_repeat.cron') }}</span>
      <Input
        :model-value="draft.cron_expr" class="tsr-cron" data-pl-part="input" placeholder="0 9 * * 1-5"
        data-testid="task-schedule-cron" @update:model-value="v => emit('update', { cron_expr: v })"
      />
      <span class="tsk-note">{{ t('pipeline.task_schedule_repeat.cron_fields') }}</span>
    </label>
    <label v-else class="tsk-row">
      <span class="tsk-field" data-pl-part="field-label">{{ t('pipeline.task_schedule_repeat.at') }}</span>
      <Input
        :model-value="draft.repeat_time" type="time" class="tsk-time" data-pl-part="input"
        data-testid="task-schedule-repeat-time" @update:model-value="v => emit('update', { repeat_time: v })"
      />
    </label>
  </div>
</template>

<style scoped>
.tsr { display: contents; }
.tsr-days { display: inline-flex; flex-wrap: wrap; gap: 0.25rem; }
.tsr-day { min-width: 2.75rem; }
.tsr-minute { width: 5rem; }
.tsr-cron { font-family: var(--font-mono, ui-monospace, monospace); width: 12rem; }
</style>

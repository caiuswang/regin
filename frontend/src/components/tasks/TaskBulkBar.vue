<script setup>
// The bar that appears once rows are selected.
//
// Every action is one request naming the ids, and partial success is the
// normal outcome — a selection of forty ideas and two running tasks archives
// the forty. The caller reports what the server changed, never what was
// selected.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import Icon from '../ui/Icon.vue'
import Select from '../ui/Select.vue'
import { PRIORITIES } from '../../utils/taskMeta.js'
import { NIGHT_WINDOW, browserTz } from '../../utils/taskSchedule.js'

const props = defineProps({
  count: { type: Number, default: 0 },
  projects: { type: Array, default: () => [] },
  // The open-backlog list holds no archived row, so it has nothing to restore.
  restorable: { type: Boolean, default: true },
})
const emit = defineEmits(['clear', 'archive', 'restore', 'priority', 'project',
                          'feature', 'delete', 'schedule'])
const { t } = useI18n()

// "Put these on the night shift": a schedule body, or null to clear.
const scheduleOptions = computed(() => [
  { value: '', label: t('pipeline.task_bulk_bar.schedule_placeholder') },
  { value: 'night', label: t('pipeline.task_bulk_bar.schedule_night') },
  { value: 'clear', label: t('pipeline.task_bulk_bar.schedule_clear') },
])
function applySchedule(value) {
  if (value === 'night') emit('schedule', { ...NIGHT_WINDOW, tz: browserTz() || undefined })
  else if (value === 'clear') emit('schedule', null)
}

// The picker is a one-shot: a pick applies, then the field empties for the
// next selection rather than claiming the rows still share that feature.
const feature = ref('')
function pickFeature(row) {
  feature.value = ''
  emit('feature', row.id)
}

const priorityOptions = computed(() => [
  { value: '', label: t('pipeline.task_bulk_bar.priority_placeholder') },
  ...PRIORITIES.map(p => ({ value: p.value, label: p.label })),
])

const projectOptions = computed(() => [
  { value: '', label: t('pipeline.task_bulk_bar.project_placeholder') },
  { value: 'none', label: t('pipeline.task_meta.no_project') },
  ...props.projects.map(p => ({ value: String(p.id), label: p.name })),
])

function apply(event, value) {
  if (!value) return
  emit(event, value)
}
</script>

<template>
  <div class="tb" role="region" :aria-label="t('pipeline.task_bulk_bar.aria')" data-testid="task-bulk">
    <span class="tb-count">{{ t('pipeline.task_bulk_bar.selected', { n: count }) }}</span>

    <Select
      model-value=""
      :options="priorityOptions"
      :aria-label="t('pipeline.task_bulk_bar.priority_aria')"
      data-testid="task-bulk-priority"
      @update:model-value="v => apply('priority', v)"
    />
    <Select
      model-value=""
      :options="projectOptions"
      :aria-label="t('pipeline.task_bulk_bar.project_aria')"
      data-testid="task-bulk-project"
      @update:model-value="v => apply('project', v)"
    />
    <Select
      model-value=""
      :options="scheduleOptions"
      :aria-label="t('pipeline.task_bulk_bar.schedule_aria')"
      data-testid="task-bulk-schedule"
      @update:model-value="applySchedule"
    />
    <FeaturePicker
      v-model="feature"
      class="tb-feature"
      :label="t('pipeline.task_bulk_bar.feature_label')"
      :placeholder="t('pipeline.task_bulk_bar.feature_placeholder')"
      testid="task-bulk-feature"
      @picked="pickFeature"
    />

    <Button
      variant="ghost"
      size="sm"
      data-testid="task-bulk-archive"
      @click="emit('archive')"
    >
      <Icon name="archive" :size="13" />
      <span>{{ t('pipeline.task_bulk_bar.archive') }}</span>
    </Button>
    <Button
      v-if="restorable"
      variant="ghost"
      size="sm"
      data-testid="task-bulk-restore"
      @click="emit('restore')"
    >
      <Icon name="refresh-cw" :size="13" />
      <span>{{ t('pipeline.task_bulk_bar.restore') }}</span>
    </Button>

    <Button
      variant="ghost"
      size="sm"
      class="tb-danger"
      data-testid="task-bulk-delete"
      @click="emit('delete')"
    >
      <Icon name="trash" :size="13" />
      <span>{{ t('common.actions.delete') }}</span>
    </Button>

    <Button
      variant="ghost"
      size="sm"
      :aria-label="t('pipeline.task_bulk_bar.clear_aria')"
      data-testid="task-bulk-clear"
      @click="emit('clear')"
    >
      <Icon name="x" :size="13" />
      <span>{{ t('common.actions.clear') }}</span>
    </Button>
  </div>
</template>

<style scoped>
.tb {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.375rem;
    padding: 0.5rem 0.75rem;
    border: 1px solid var(--color-primary);
    border-radius: var(--radius-lg);
    background: var(--color-info-soft);
}
.tb-feature { flex: 0 1 14rem; }
.tb-danger { color: var(--color-danger); }
.tb-count {
    font-size: 0.8125rem;
    font-weight: 600;
    color: var(--color-fg);
    font-variant-numeric: tabular-nums;
    margin-right: 0.25rem;
}
</style>

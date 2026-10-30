<script setup>
// Pick the feature a task (or a selection) moves to. The pick is not the
// write: the host confirms it first, naming both ends.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Dialog from '../ui/Dialog.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'

const props = defineProps({
  tasks: { type: Array, default: null },
  featureId: { type: Number, required: true },
})
const emit = defineEmits(['close', 'picked'])
const { t } = useI18n()

const query = ref('')
const same = ref(false)
watch(() => props.tasks, () => { query.value = ''; same.value = false })

const open = computed({
  get: () => !!props.tasks,
  set: (v) => { if (!v) emit('close') },
})
const title = computed(() => (props.tasks?.length === 1
  ? t('misc.feature_task_verbs.move_dialog_one', { id: props.tasks[0].id })
  : t('misc.feature_task_verbs.move_dialog_many', { n: props.tasks?.length || 0 })))

function picked(row) {
  if (row.id === props.featureId) {
    same.value = true
    return
  }
  emit('picked', row)
}
</script>

<template>
  <Dialog v-model:open="open" :title="title" data-pl-part="dialog" :description="t('misc.feature_task_verbs.move_dialog_sub')">
    <div data-testid="feature-task-move">
      <FeaturePicker
        v-model="query"
        :label="t('misc.feature_task_verbs.move_label')"
        testid="feature-task-move-picker"
        @picked="picked"
      />
      <p v-if="same" class="ftmd-note" role="alert" data-testid="feature-task-move-same">
        {{ t('misc.feature_task_verbs.move_same') }}
      </p>
    </div>
  </Dialog>
</template>

<style scoped>
.ftmd-note { margin: 0.5rem 0 0; font-size: 0.8125rem; color: var(--color-amber-800); }
</style>

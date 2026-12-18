<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Dialog from '../ui/Dialog.vue'
import Button from '../ui/Button.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import BatchArmRow from './BatchArmRow.vue'
import BatchArmShared from './BatchArmShared.vue'
import { offersArm } from '../../composables/useFeatureTaskVerbs.js'
import { useBatchArm } from '../../composables/useBatchArm.js'

const props = defineProps({
  tasks: { type: Array, required: true },
  sliceFeatureId: { type: Number, default: null },
})
const emit = defineEmits(['close', 'accepted'])
const { t } = useI18n()
const selected = props.tasks.length
const eligible = props.sliceFeatureId == null ? props.tasks.filter(offersArm) : props.tasks
const skipped = props.sliceFeatureId == null ? props.tasks.filter(task => !offersArm(task)) : []
const { rows, loading, error, saving, submitError, prepare, submit, ready, changeShared } =
  useBatchArm(eligible, ids => emit('accepted', ids), props.sliceFeatureId)
const counts = ref(null)
const remaining = computed(() => loading.value || error.value ? eligible.length : rows.value.length)

async function apply() {
  if (await submit()) emit('close')
}
function close() {
  if (!saving.value) emit('close')
}
onMounted(prepare)
</script>

<template>
  <Dialog
    :open="true" :title="t('pipeline.batch_arm.title')" :description="t('pipeline.task_arm_sheet.hint')"
    wide data-pl-part="dialog" data-testid="batch-arm"
    @open-auto-focus="counts?.focus()" @update:open="v => !v && close()"
  >
    <template #mark><PlGlyph kind="dialog.arm" :scale="2" /></template>
    <p ref="counts" tabindex="-1" aria-live="polite">
      {{ t('pipeline.batch_arm.counts', { selected, remaining, skipped: skipped.length }) }}
    </p>
    <p v-for="task in skipped" :key="task.id">{{ t('pipeline.batch_arm.skipped', { id: task.id, status: task.status }) }}</p>
    <p v-if="loading" role="status">{{ t('pipeline.batch_arm.reading') }}</p>
    <div v-else-if="error" role="alert" data-pl-part="batch-arm-warning">
      {{ error }} <Button data-pl-part="key" @click="prepare">{{ t('pipeline.batch_arm.retry') }}</Button>
    </div>
    <fieldset v-else :disabled="saving" class="batch-fields" data-testid="batch-arm-form">
      <BatchArmShared :rows="rows" :disabled="saving" @change="changeShared" />
      <BatchArmRow v-for="row in rows" :key="row.task.id" :row="row" :disabled="saving" />
      <p v-if="submitError" role="alert" data-pl-part="batch-arm-warning">{{ submitError }}</p>
    </fieldset>
    <template #footer>
      <Button variant="ghost" data-pl-part="key" :disabled="saving" @click="close">{{ t('pipeline.batch_arm.close') }}</Button>
      <Button variant="primary" data-pl-part="key--primary" :disabled="!ready" data-testid="batch-arm-submit" @click="apply">
        {{ saving ? t('pipeline.batch_arm.arming') : t('pipeline.batch_arm.submit', { n: remaining }) }}
      </Button>
    </template>
  </Dialog>
</template>

<style scoped>
.batch-fields { border: 0; padding: 0; margin: .75rem 0 0; min-width: 0; display: grid; gap: 1rem; }
</style>

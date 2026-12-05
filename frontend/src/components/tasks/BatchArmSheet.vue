<script setup>
import { useI18n } from 'vue-i18n'
const { t } = useI18n()
import { onMounted } from 'vue'
import Dialog from '../ui/Dialog.vue'
import Button from '../ui/Button.vue'
import BatchArmRow from './BatchArmRow.vue'
import BatchArmShared from './BatchArmShared.vue'
import { offersArm } from '../../composables/useFeatureTaskVerbs.js'
import { useBatchArm } from '../../composables/useBatchArm.js'

const props = defineProps({ tasks: { type: Array, required: true } })
const emit = defineEmits(['close', 'accepted'])
const eligible = props.tasks.filter(offersArm)
const skipped = props.tasks.filter(task => !offersArm(task))
const { rows, loading, error, saving, prepare, submit, ready, changeShared } = useBatchArm(eligible, id => emit('accepted', id))
async function apply() {
  await submit()
  if (!rows.value.length) emit('close')
}
const close = () => { if (!saving.value) emit('close') }
onMounted(prepare)
</script>

<template>
  <Dialog :open="true" :title="t('pipeline.batch_arm.title')" :description="t('pipeline.task_arm_sheet.hint')" wide data-testid="batch-arm" @update:open="v => !v && close()">
    <p>{{ t('pipeline.batch_arm.counts', { selected: tasks.length, eligible: eligible.length, skipped: skipped.length }) }}</p>
    <p v-for="task in skipped" :key="task.id">{{ t('pipeline.batch_arm.skipped', { id: task.id, status: task.status }) }}</p>
    <p v-if="loading" role="status">{{ t('pipeline.batch_arm.reading') }}</p>
    <div v-else-if="error" role="alert">{{ error }} <Button @click="prepare">{{ t('pipeline.batch_arm.retry') }}</Button></div>
    <fieldset v-else :disabled="saving" class="batch-fields">
      <BatchArmShared :rows="rows" @change="changeShared" />
      <BatchArmRow v-for="row in rows" :key="row.task.id" :row="row" />
    </fieldset>
    <template #footer>
      <Button :disabled="saving" @click="close">{{ t('pipeline.batch_arm.close') }}</Button>
      <Button :disabled="!ready" data-testid="batch-arm-submit" @click="apply">{{ saving ? t('pipeline.batch_arm.arming') : t('pipeline.batch_arm.submit') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.batch-fields { border: 0; padding: 0; min-width: 0; display: grid; gap: 1rem; }
</style>

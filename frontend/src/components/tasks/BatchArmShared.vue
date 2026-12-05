<script setup>
import { useI18n } from 'vue-i18n'
const { t } = useI18n()
import Select from '../ui/Select.vue'
import Input from '../ui/Input.vue'
const props = defineProps({ rows: { type: Array, required: true } })
const emit = defineEmits(['change'])
const MIXED = '__mixed__'
const fields = ['provider', 'model', 'effort', 'permission_mode', 'launch', 'skills', 'skillArgs', 'one_shot']
function value(field) {
  const values = props.rows.map(row => field === 'model' && row.draft.model === '__custom__' ? row.draft.modelCustom : row.draft[field])
  return values.length && values.every(v => JSON.stringify(v) === JSON.stringify(values[0])) ? values[0] : MIXED
}
function choices(field) {
  const values = props.rows.flatMap(({ arm, draft }) => {
    if (field === 'provider') return arm.providerOptions.value
    if (field === 'model') return arm.modelOptions(draft.provider)
    if (field === 'effort') return arm.effortOptions(draft)
    if (field === 'permission_mode') return arm.modeOptions(draft.provider)
    if (field === 'launch') return arm.launchOptions(draft.provider)
    return [{ value: true, label: t('pipeline.batch_arm.on') }, { value: false, label: t('pipeline.batch_arm.off') }]
  })
  const unique = [...new Map(values.map(v => [v.value, v])).values()]
  const current = value(field)
  if (current !== MIXED && !unique.some(v => v.value === current)) unique.push({ value: current, label: current || t('pipeline.batch_arm.server_default') })
  return [{ value: MIXED, label: current === MIXED ? t('pipeline.batch_arm.mixed') : t('pipeline.batch_arm.keep') }, ...unique]
}
function change(field, next) { if (next !== MIXED) emit('change', field, field === 'skills' ? next.split(',').map(v => v.trim()).filter(Boolean) : next) }
</script>

<template>
  <div class="batch-shared">
    <label v-for="field in fields" :key="field">
      {{ t(`pipeline.batch_arm.${field}`) }}
      <Input v-if="['skills', 'skillArgs'].includes(field)" :model-value="value(field) === MIXED ? '' : field === 'skills' ? value(field).join(', ') : value(field)" :placeholder="value(field) === MIXED ? t('pipeline.batch_arm.mixed') : ''" :aria-label="t(`pipeline.batch_arm.${field}`)" @update:model-value="v => change(field, v)" />
      <Select v-else :model-value="value(field)" :options="choices(field)" :aria-label="t(`pipeline.batch_arm.${field}`)" :data-testid="`batch-arm-${field}`" @update:model-value="v => change(field, v)" />
    </label>
    <Input v-if="rows.some(r => r.draft.model === '__custom__')" :aria-label="t('pipeline.batch_arm.custom_model')" :placeholder="t('pipeline.batch_arm.custom_model')" @update:model-value="v => emit('change', 'modelCustom', v)" />
  </div>
</template>

<style scoped>
.batch-shared { display: grid; grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr)); gap: .75rem; }
</style>

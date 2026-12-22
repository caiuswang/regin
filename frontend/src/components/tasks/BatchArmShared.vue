<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { TURN_OPTION_FIELDS } from '../../utils/launchVocabulary.js'
const { t } = useI18n()
import Select from '../ui/Select.vue'
import Input from '../ui/Input.vue'
import { CUSTOM_MODEL } from '../../composables/useTaskArm.js'
const props = defineProps({
  rows: { type: Array, required: true },
  disabled: { type: Boolean, default: false },
})
const emit = defineEmits(['change'])
const MIXED = '__mixed__'
function rowsFor(field) {
  return TURN_OPTION_FIELDS.includes(field)
    ? props.rows.filter(({ arm, draft }) => arm.turnOptions(draft, field).length)
    : props.rows
}
const fields = computed(() => [
  'provider', 'model', 'effort',
  ...TURN_OPTION_FIELDS.filter(field => rowsFor(field).length),
  'permission_mode', 'launch', 'skills', 'skillArgs', 'one_shot',
])
const fieldLabel = field => TURN_OPTION_FIELDS.includes(field)
  ? t(`sessions.session_config.keys.${field}`)
  : t(`pipeline.batch_arm.${field}`)
function value(field) {
  const values = rowsFor(field).map(row => row.draft[field])
  if (field === 'model' && values.every(v => v === CUSTOM_MODEL) && value('modelCustom') === MIXED) return MIXED
  return values.length && values.every(v => JSON.stringify(v) === JSON.stringify(values[0])) ? values[0] : MIXED
}
function choices(field) {
  const values = props.rows.flatMap(({ arm, draft }) => {
    if (field === 'provider') return arm.providerOptions.value
    if (field === 'model') return arm.modelOptions(draft.provider)
    if (field === 'effort') return arm.effortOptions(draft)
    if (TURN_OPTION_FIELDS.includes(field)) return arm.turnOptions(draft, field)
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
  <div class="batch-shared" data-testid="batch-arm-shared">
    <label v-for="field in fields" :key="field">
      <span data-pl-part="field-label">{{ fieldLabel(field) }}</span>
      <Input
        v-if="['skills', 'skillArgs'].includes(field)"
        data-pl-part="input"
        :model-value="value(field) === MIXED ? '' : field === 'skills' ? value(field).join(', ') : value(field)"
        :placeholder="value(field) === MIXED ? t('pipeline.batch_arm.mixed') : ''"
        :aria-label="fieldLabel(field)"
        @change="change(field, $event.target.value)"
      />
      <Select
        v-else block :disabled="disabled" :model-value="value(field)" :options="choices(field)"
        data-pl-part="input" :aria-label="fieldLabel(field)" :data-testid="`batch-arm-${field}`"
        @update:model-value="v => change(field, v)"
      />
    </label>
    <label v-if="rows.some(r => r.draft.model === CUSTOM_MODEL)">
      <span data-pl-part="field-label">{{ t('pipeline.batch_arm.custom_model') }}</span>
      <Input
        data-pl-part="input"
        :model-value="value('modelCustom') === MIXED ? '' : value('modelCustom')"
        :placeholder="value('modelCustom') === MIXED ? t('pipeline.batch_arm.mixed') : ''"
        @update:model-value="v => emit('change', 'modelCustom', v)"
      />
    </label>
  </div>
</template>

<style scoped>
.batch-shared { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: .75rem; }
.batch-shared > label { display: grid; align-content: start; min-width: 0; gap: .25rem; overflow-wrap: anywhere; }
</style>

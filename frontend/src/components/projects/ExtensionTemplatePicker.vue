<script setup>
// Copies an extension's layout preset or stage template into this scope (R2).
// Offered while the extension is enabled here, trusted or not: no code runs.
// Applying copies, so removing the extension later changes nothing (I6).
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import { useConfirm } from '../../composables/useConfirm'
import { useFlash } from '../../composables/useFlash'

const props = defineProps({
  kind: { type: String, required: true, validator: v => ['layout_presets', 'stage_templates'].includes(v) },
  projectId: { type: [String, Number, null], default: null },
})
const emit = defineEmits(['applied'])
const { t } = useI18n()
const { flash } = useFlash()
const { confirm } = useConfirm()

const isPreset = computed(() => props.kind === 'layout_presets')
const scope = computed(() => (props.projectId == null ? null : Number(props.projectId)))
const rows = ref([])
const picked = ref('')
const busy = ref(false)

const options = computed(() => rows.value.filter(r => r.offers_data).flatMap(r => (r.contributes?.[props.kind] || [])
  .map(c => ({ value: `${r.id}/${c.key}`, label: `${c.label} · ${r.name || r.id}` }))))

async function load() {
  const qs = scope.value == null ? '' : `?project=${scope.value}`
  try {
    rows.value = (await api.get(`/extensions${qs}`)).extensions || []
  } catch {
    rows.value = []
  }
  if (!options.value.some(o => o.value === picked.value)) picked.value = options.value[0]?.value || ''
}
watch(scope, load, { immediate: true })

async function apply() {
  const option = options.value.find(o => o.value === picked.value)
  if (!option) return
  if (isPreset.value && !(await confirm(t('pipeline.extension_templates.preset_confirm', { label: option.label }),
    t('pipeline.extension_templates.preset_confirm_body'), true))) return
  const [extId, key] = picked.value.split('/')
  const path = isPreset.value ? 'presets' : 'stage-templates'
  busy.value = true
  try {
    const res = await api.post(`/extensions/${encodeURIComponent(extId)}/${path}/${encodeURIComponent(key)}/apply`,
      { project: scope.value })
    if (res?.ok === false) {
      flash(res.msg || t('pipeline.extension_templates.refused'), 'error')
      return
    }
    flash(t('pipeline.extension_templates.applied', { label: option.label }), 'success')
    emit('applied', res)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div v-if="options.length" class="xt" :data-testid="isPreset ? 'apply-preset' : 'apply-stage-template'">
    <span class="xt-label">{{ isPreset ? t('pipeline.extension_templates.preset_label') : t('pipeline.extension_templates.stage_label') }}</span>
    <Select
      v-model="picked" :options="options" :disabled="busy" data-pl-part="input"
      :aria-label="isPreset ? t('pipeline.extension_templates.preset_label') : t('pipeline.extension_templates.stage_label')"
    />
    <Button variant="secondary" size="sm" :disabled="!picked || busy" data-testid="apply-template" @click="apply">
      {{ t('pipeline.extension_templates.apply') }}
    </Button>
  </div>
</template>

<style scoped>
.xt { display: flex; flex-wrap: wrap; align-items: center; gap: 0.6rem; min-width: 0; }
.xt-label { font-size: 11px; font-weight: 600; color: var(--color-fg-subtle); }
</style>

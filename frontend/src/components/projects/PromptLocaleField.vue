<script setup>
// The language a task run's prompt is *written* in — orthogonal to the
// output language beside it, which is the language the agent replies in.
// Blank follows the output language; the label names what that infers today.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import { useFlash } from '../../composables/useFlash'
import { promptLocaleLabel } from '../../composables/usePromptLocaleVersions'

const props = defineProps({
  projectId: { type: [String, Number], required: true },
  canWrite: { type: Boolean, default: false },
  refreshKey: { type: Number, default: 0 },
})
const emit = defineEmits(['saved'])

const { t } = useI18n()
const { flash } = useFlash()
const value = ref('')
const saved = ref('')
const inferred = ref('')
const locales = ref([])
const error = ref('')
const busy = ref(false)

const dirty = computed(() => value.value !== saved.value)
const options = computed(() => [
  { value: '', label: t('pipeline.prompt_locale_field.follow', { lang: promptLocaleLabel(inferred.value) }) },
  ...locales.value.map(l => ({ value: l.id, label: l.label })),
])

async function load() {
  const sentFor = props.projectId
  error.value = ''
  try {
    const body = await api.get(`/projects/${props.projectId}/prompt-locale`)
    if (sentFor !== props.projectId) return
    saved.value = body.prompt_locale || ''
    inferred.value = body.inferred
    locales.value = body.locales || []
    value.value = saved.value
  } catch (e) {
    if (sentFor === props.projectId) error.value = e?.message || String(e)
  }
}

watch(() => [props.projectId, props.refreshKey], load, { immediate: true })

async function save() {
  if (busy.value || !dirty.value) return
  busy.value = true
  try {
    const res = await api.patch(`/projects/${props.projectId}/prompt-locale`,
      { prompt_locale: value.value || null })
    if (res?.ok === false) {
      flash(res.msg || t('pipeline.prompt_locale_field.refused'), 'error')
      return
    }
    flash(t('pipeline.prompt_locale_field.saved_flash',
      { lang: promptLocaleLabel(res.effective) }), 'success')
    emit('saved')
    await load()
  } catch (e) {
    flash(e?.message || String(e), 'error')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="plf" data-testid="project-prompt-locale">
    <span id="plf-label" class="plf-label" data-pl-part="meta-label">{{ t('pipeline.prompt_locale_field.label') }}</span>
    <p v-if="error" class="plf-fail" role="alert" data-testid="project-prompt-locale-error">{{ error }}</p>
    <form v-else class="plf-row" @submit.prevent="save">
      <Select
        v-model="value"
        :options="options"
        :disabled="!canWrite || busy"
        aria-labelledby="plf-label"
        data-testid="project-prompt-locale-select"
      />
      <Button v-if="canWrite" type="submit" size="sm" :disabled="busy || !dirty" data-testid="project-prompt-locale-save">
        {{ t('common.actions.save') }}
      </Button>
    </form>
    <p class="plf-note">{{ t('pipeline.prompt_locale_field.note') }}</p>
  </div>
</template>

<style scoped>
.plf { display: flex; flex-direction: column; gap: 0.35rem; min-width: 0; }
.plf-label { font-size: 11px; font-weight: 600; color: var(--color-fg-subtle); }
.plf-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; min-width: 0; }
.plf-note { font-size: 12px; color: var(--color-fg-muted); }
.plf-fail { font-size: 12px; color: var(--color-danger); }
</style>

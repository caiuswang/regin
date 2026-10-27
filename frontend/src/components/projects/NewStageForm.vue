<script setup>
// Appends a custom stage. The key is the step's identity
// (`feature:<id>:<key>`) and never changes, so it is derived from the label
// until the operator types one of their own.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import { STAGE_ROLES } from '../../composables/useProjectStages'

const props = defineProps({
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
})
const emit = defineEmits(['add'])
const { t } = useI18n()

const KEY_RE = /^[a-z][a-z0-9-]{0,31}$/
const label = ref('')
const key = ref('')
const role = ref('spec')
const keyTouched = ref(false)

const slug = text => text.toLowerCase().replace(/[^a-z0-9]+/g, '-')
  .replace(/^[^a-z]+/, '').replace(/-+$/, '').slice(0, 32)
watch(label, (text) => { if (!keyTouched.value) key.value = slug(text) })

const keyOk = computed(() => KEY_RE.test(key.value))
const ready = computed(() => !!label.value.trim() && keyOk.value && !props.busy)

function submit() {
  if (!ready.value) return
  emit('add', { key: key.value, label: label.value.trim(), role: role.value })
}

function reset() {
  label.value = ''
  key.value = ''
  role.value = 'spec'
  keyTouched.value = false
}
defineExpose({ reset })
</script>

<template>
  <form class="nsf" data-testid="stage-new" @submit.prevent="submit">
    <span class="nsf-title" data-pl-part="group-label">{{ t('pipeline.new_stage_form.title') }}</span>
    <label class="nsf-field nsf-field--label">
      <span class="nsf-label" data-pl-part="field-label">{{ t('pipeline.new_stage_form.label') }}</span>
      <Input v-model="label" :placeholder="t('pipeline.new_stage_form.label_placeholder')" :disabled="busy" data-pl-part="input" data-testid="stage-new-label" />
    </label>
    <label class="nsf-field">
      <span class="nsf-label" data-pl-part="field-label">{{ t('pipeline.new_stage_form.key') }}</span>
      <Input
        v-model="key" :placeholder="t('pipeline.new_stage_form.key_placeholder')" :disabled="busy" :error="!!key && !keyOk"
        data-pl-part="input" data-testid="stage-new-key" @input="keyTouched = true"
      />
    </label>
    <label class="nsf-field nsf-field--role">
      <span class="nsf-label" data-pl-part="field-label">{{ t('pipeline.new_stage_form.role') }}</span>
      <Select v-model="role" :options="STAGE_ROLES" :disabled="busy" :aria-label="t('pipeline.new_stage_form.role_aria')" data-pl-part="input" data-testid="stage-new-role" />
    </label>
    <Button type="submit" variant="primary" size="sm" class="nsf-submit" :disabled="!ready" data-pl-part="key--primary" data-testid="stage-new-submit">
      {{ t('pipeline.new_stage_form.submit') }}
    </Button>
    <p v-if="key && !keyOk" class="nsf-hint">{{ t('pipeline.new_stage_form.key_hint') }}</p>
    <p v-if="error" class="nsf-error" role="alert" data-testid="stage-new-error">{{ error }}</p>
  </form>
</template>

<style scoped>
.nsf { display: flex; flex-wrap: wrap; align-items: flex-end; gap: 0.6rem; width: 100%; }
.nsf-title {
    flex-basis: 100%; font-size: 11px; font-weight: 600; letter-spacing: 0.04em;
    text-transform: uppercase; color: var(--color-fg-subtle);
}
.nsf-field { display: flex; flex-direction: column; gap: 0.2rem; flex: 1 1 9rem; min-width: 9rem; max-width: 16rem; }
.nsf-field--role { flex: 0 1 8rem; min-width: 7rem; }
.nsf-field :deep(.input) { height: 32px; }
.nsf-submit { height: 32px; }
.nsf-label { font-size: 11px; font-weight: 600; color: var(--color-fg-subtle); }
.nsf-hint, .nsf-error { flex-basis: 100%; font-size: 11.5px; }
.nsf-hint { color: var(--color-fg-muted); }
.nsf-error { color: var(--color-danger); }
</style>

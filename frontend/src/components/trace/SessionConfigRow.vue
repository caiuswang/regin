<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import { turnOptionLabel } from '../../utils/launchVocabulary.js'

const props = defineProps({
  setting: { type: Object, required: true },
  // The live pick not yet applied, or the resume draft.
  draft: { type: String, default: '' },
  applying: { type: Boolean, default: false },
  // Another row's apply is in flight — one change at a time.
  locked: { type: Boolean, default: false },
  error: { type: String, default: '' },
  notice: { type: String, default: '' },
})
const emit = defineEmits(['update:draft', 'apply'])
const { t } = useI18n()

const key = computed(() => props.setting.key)
const mode = computed(() => props.setting.mode)
const valueLabel = value => turnOptionLabel(t, key.value, value)
const effective = computed(() => props.setting.effective
  ? valueLabel(props.setting.effective)
  : t('sessions.session_config.unknown'))
const canEdit = computed(() => ['live', 'next_turn'].includes(mode.value))
const options = computed(() => [
  ...(mode.value === 'resume' ? [{ value: '', label: t('sessions.session_config.keep_current') }] : []),
  ...(props.setting.choices || []).map((c) => ({ value: c, label: valueLabel(c) })),
])
const canApply = computed(() =>
  !!props.draft && props.draft !== (props.setting.pending ?? props.setting.effective)
  && !props.applying && !props.locked)
</script>

<template>
  <div class="cfg-row" :data-testid="`session-config-${key}`" :data-mode="mode">
    <div class="cfg-head">
      <span class="cfg-label">{{ t(`sessions.session_config.keys.${key}`) }}</span>
      <span class="cfg-value" data-testid="session-config-effective">{{ effective }}</span>
      <span class="cfg-badge" :class="`cfg-badge-${mode}`">{{ t(`sessions.session_config.modes.${mode}`) }}</span>
    </div>
    <p v-if="mode === 'readonly'" class="cfg-note" data-testid="session-config-reason">
      {{ t(`sessions.session_config.reasons.${setting.reason}`) }}
    </p>
    <div v-else class="cfg-control">
      <Select
        :model-value="draft || setting.pending || ''"
        :options="options"
        :placeholder="t('sessions.session_config.choose')"
        :disabled="applying"
        :aria-label="t(`sessions.session_config.keys.${key}`)"
        data-testid="session-config-select"
        @update:model-value="emit('update:draft', $event)"
      />
      <Button
        v-if="canEdit"
        size="sm"
        variant="secondary"
        :disabled="!canApply"
        data-testid="session-config-apply"
        @click="emit('apply')"
      >{{ applying ? t('sessions.session_config.applying') : t(mode === 'next_turn' ? 'sessions.session_config.schedule' : 'sessions.session_config.apply') }}</Button>
    </div>
    <p v-if="mode === 'live'" class="cfg-note">{{ t('sessions.session_config.scope_live') }}</p>
    <p v-else-if="mode === 'resume'" class="cfg-note">{{ t('sessions.session_config.scope_resume') }}</p>
    <p v-if="error" class="cfg-error" role="alert" data-testid="session-config-error">{{ error }}</p>
    <p v-else-if="setting.pending" class="cfg-ok" role="status">
      {{ t('sessions.session_config.scheduled', { value: valueLabel(setting.pending) }) }}
    </p>
    <p v-else-if="notice" class="cfg-ok" role="status" data-testid="session-config-notice">{{ notice }}</p>
  </div>
</template>

<style scoped>
.cfg-row { display: flex; flex-direction: column; gap: 0.25rem; padding: 0.5rem 0; }
.cfg-row + .cfg-row { border-top: 1px solid var(--color-border); }
.cfg-head { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
.cfg-label { font-weight: 600; color: var(--color-fg); }
.cfg-value { font-family: var(--font-mono, monospace); color: var(--color-fg); overflow-wrap: anywhere; }
.cfg-badge { border: 1px solid var(--color-border); border-radius: 999px; padding: 0 0.5rem; font-size: 0.6875rem; color: var(--color-fg-muted); }
.cfg-badge-live { color: var(--color-success, var(--color-fg)); }
.cfg-control { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
.cfg-note { margin: 0; color: var(--color-fg-muted); }
.cfg-error { margin: 0; color: var(--color-danger); }
.cfg-ok { margin: 0; color: var(--color-fg-muted); }
</style>

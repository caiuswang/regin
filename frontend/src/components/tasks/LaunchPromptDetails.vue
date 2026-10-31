<script setup>
// The launch prompt inline and collapsed, for a form that is choosing the
// parameters the prompt depends on. Fetched only once opened.
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import LaunchPromptMeta from './LaunchPromptMeta.vue'
import PromptSegments from './PromptSegments.vue'
import { useLaunchPromptPreview } from '../../composables/useLaunchPromptPreview.js'

const props = defineProps({
  taskId: { type: Number, required: true },
  // Anything that changes what the run would be told (a re-arm, an edit).
  refreshKey: { type: String, default: '' },
})
const { t } = useI18n()

const open = ref(false)
const { loading, error, preview } = useLaunchPromptPreview(
  () => props.taskId, () => props.refreshKey, () => open.value)

function onToggle(event) { open.value = event.target.open }
</script>

<template>
  <details class="lpd" :open="open" @toggle="onToggle">
    <summary class="lpd-summary">
      <span class="lpd-title">{{ t('pipeline.launch_prompt_preview.title') }}</span>
      <LaunchPromptMeta v-if="preview" :preview="preview" />
    </summary>
    <p v-if="error" class="lpd-error" role="alert" data-testid="launch-prompt-error">
      {{ t('pipeline.launch_prompt_preview.error', { error }) }}
    </p>
    <p v-else-if="loading && !preview" class="lpd-note">{{ t('pipeline.launch_prompt_preview.building') }}</p>
    <template v-else-if="preview">
      <p v-if="preview.run_id_placeholder" class="lpd-note" data-testid="launch-prompt-placeholder">
        {{ t('pipeline.launch_prompt_preview.placeholder') }}
      </p>
      <PromptSegments :preview="preview" />
    </template>
  </details>
</template>

<style scoped>
.lpd {
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-bg-elevated, var(--color-bg));
    min-width: 0;
}
.lpd-summary {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem;
    padding: 0.6rem 0.9rem;
    cursor: pointer;
    font-size: 0.8125rem;
}
.lpd-title { font-weight: 600; color: var(--color-fg); }
.lpd-note, .lpd-error {
    padding: 0 0.9rem 0.6rem;
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
}
.lpd-error { color: var(--color-danger); }
</style>

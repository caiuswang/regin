<script setup>
// The exact text the task's next run would be launched with, read from the
// same builder the launch calls. A one-line entry on the sidebar (its locale
// and how many blocks it holds) that opens the full segmented view in a sheet:
// drawn inline, a long prompt pushed everything under it off the page.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Dialog from '../ui/Dialog.vue'
import LaunchPromptMeta from './LaunchPromptMeta.vue'
import PromptSegments from './PromptSegments.vue'
import { groupSegments } from '../../utils/promptSegments.js'
import { promptLocaleLabel } from '../../composables/usePromptLocaleVersions.js'
import { useLaunchPromptPreview } from '../../composables/useLaunchPromptPreview.js'

const props = defineProps({
  taskId: { type: Number, required: true },
  // Anything that changes what the run would be told (a re-arm, an edit).
  refreshKey: { type: String, default: '' },
})

const { t } = useI18n()

const open = ref(false)
// Read up front, unlike the arm sheet's collapsed copy: the entry line names
// the prompt's locale and block count before anyone opens it.
const { loading, error, preview } = useLaunchPromptPreview(() => props.taskId, () => props.refreshKey)

const blockCount = computed(() => groupSegments(preview.value?.segments || []).length)
const localeName = computed(() => (preview.value?.locale ? promptLocaleLabel(preview.value.locale) : ''))
</script>

<template>
  <Card data-testid="launch-prompt-entry" data-pl-part="sheet">
    <div class="lpp-row">
      <p class="lpp-line">
        <span class="lpp-title">{{ t('pipeline.launch_prompt_preview.title') }}</span>
        <template v-if="preview">
          <span v-if="localeName" data-testid="launch-prompt-locale"> · {{ localeName }}</span>
          <span data-testid="launch-prompt-blocks"> · {{ t('pipeline.launch_prompt_preview.blocks', { n: blockCount }, blockCount) }}</span>
        </template>
        <span v-else-if="loading" class="lpp-note"> · {{ t('pipeline.launch_prompt_preview.building') }}</span>
      </p>
      <Button
        variant="secondary" size="sm" :disabled="!preview && !error"
        data-testid="launch-prompt-open" @click="open = true"
      >{{ t('pipeline.launch_prompt_preview.open') }}</Button>
    </div>
    <p v-if="error" class="lpp-error" role="alert" data-testid="launch-prompt-error">
      {{ t('pipeline.launch_prompt_preview.error', { error }) }}
    </p>
  </Card>

  <Dialog
    v-if="open" v-model:open="open" wide
    :title="t('pipeline.launch_prompt_preview.title')"
    data-testid="launch-prompt-sheet"
    data-pl-part="dialog"
  >
    <p v-if="error" class="lpp-error" role="alert">
      {{ t('pipeline.launch_prompt_preview.error', { error }) }}
    </p>
    <template v-else-if="preview">
      <div class="lpp-meta">
        <LaunchPromptMeta :preview="preview" />
      </div>
      <p v-if="preview.run_id_placeholder" class="lpp-note" data-testid="launch-prompt-placeholder">
        {{ t('pipeline.launch_prompt_preview.placeholder') }}
      </p>
      <PromptSegments :preview="preview" />
    </template>
  </Dialog>
</template>

<style scoped>
.lpp-row { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
.lpp-line { min-width: 0; font-size: 0.8125rem; color: var(--color-fg-muted); overflow-wrap: anywhere; }
.lpp-title { font-weight: 600; color: var(--color-fg); }
.lpp-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; margin-bottom: 0.5rem; font-size: 0.8125rem; }
.lpp-note { font-size: 0.8125rem; color: var(--color-fg-muted); margin-bottom: 0.5rem; }
.lpp-error { margin-top: 0.375rem; font-size: 0.8125rem; color: var(--color-danger); }
</style>

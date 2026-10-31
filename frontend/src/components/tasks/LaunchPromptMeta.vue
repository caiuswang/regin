<script setup>
// Which output language the prompt asks for and where that setting came from:
// the line drawn above the prompt itself.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  preview: { type: Object, required: true },
})
const { t } = useI18n()

const SOURCE_LABEL = {
  project: 'pipeline.launch_prompt_preview.source.project',
  default: 'pipeline.launch_prompt_preview.source.default',
  none: 'pipeline.launch_prompt_preview.source.none',
}

const languageLine = computed(() => (props.preview.language_source === 'none'
  ? t('pipeline.launch_prompt_preview.no_language') : props.preview.language))
const sourceLabel = computed(() => {
  const key = SOURCE_LABEL[props.preview.language_source]
  return key ? t(key) : props.preview.language_source
})
</script>

<template>
  <span class="lpm-lang" data-testid="launch-prompt-language">{{ languageLine }}</span>
  <span class="lpm-tag" :data-source="preview.language_source" data-testid="launch-prompt-source">{{ sourceLabel }}</span>
</template>

<style scoped>
.lpm-lang { color: var(--color-fg-muted); overflow-wrap: anywhere; }
.lpm-tag {
    font-size: 11px;
    padding: 0 0.45rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    color: var(--color-fg-muted);
}
.lpm-tag[data-source="none"] { border-style: dashed; }
</style>

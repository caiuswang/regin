<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import PromptSkeletonsPanel from '../components/PromptSkeletonsPanel.vue'
import PromptTemplatesPanel from '../components/PromptTemplatesPanel.vue'
import Tabs from '../components/ui/Tabs.vue'
import { useTabRoute } from '../composables/useTabRoute'

// The deep-grader judge prompts (grader-correctness / grader-process) are now
// registered skeletons under "Agent prompts", so there is no separate grader
// tab. Grader aspects + judge provider still live in the Grades → Grader
// settings panel (GradeAspectsConfig).
const { t } = useI18n()
const TABS = computed(() => [
  { value: 'skeletons', label: t('guidance.prompt_templates_view.tab_skeletons') },
  { value: 'fragments', label: t('guidance.prompt_templates_view.tab_fragments') },
])
const tab = useTabRoute({ default: 'skeletons', valid: ['skeletons', 'fragments'], resets: ['category'] })
</script>

<template>
  <div>
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('guidance.prompt_templates_view.eyebrow') }}</div>
        <h1 class="page-title">{{ t('guidance.prompt_templates_view.title') }}</h1>
        <p class="page-subtitle">{{ t('guidance.prompt_templates_view.subtitle') }}</p>
      </div>
    </header>

    <Tabs v-model="tab" :tabs="TABS" variant="underline" class="mb-5" />

    <PromptSkeletonsPanel v-if="tab === 'skeletons'" />
    <PromptTemplatesPanel v-else />
  </div>
</template>

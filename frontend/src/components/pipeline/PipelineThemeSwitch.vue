<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Select from '../ui/Select.vue'
import { choiceLabel, usePipelineTheme } from '../../composables/usePipelineTheme'

const { t } = useI18n()
const { themes, preference, activeId, setPreference } = usePipelineTheme()
const options = computed(() => themes.value.map(entry => ({ value: entry.id, label: choiceLabel(t, entry) })))
// Names the theme on screen: after a failed load that is classic, though the
// stored preference still says otherwise.
const model = computed({ get: () => activeId.value ?? preference.value, set: setPreference })
</script>

<template>
  <Select
    v-model="model"
    :options="options"
    bare
    class="pl-theme-switch"
    :aria-label="t('pipeline.pipeline_theme_switch.aria')"
    data-testid="pipeline-theme-switch"
    data-pl-part="theme-switch"
  />
</template>


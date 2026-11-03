<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Badge from './Badge.vue'

const props = defineProps({
  coverage: { type: Array, default: () => [] },
  providers: { type: Array, default: () => [] },
})

const { t } = useI18n()

const names = computed(() => Object.fromEntries(props.providers.map(p => [p.id, p.name])))

function color(c) {
  if (!c.scope) return 'gray'
  return c.tracked ? 'green' : 'blue'
}

function label(c) {
  const scope = c.scope ? t(`guidance.skill_coverage.scope.${c.scope}`) : '—'
  return `${names.value[c.provider] || c.provider} · ${scope}`
}

function title(c) {
  if (!c.scope) return t('guidance.skill_coverage.not_visible')
  const key = c.tracked ? 'tracked_via' : 'untracked_via'
  return t(`guidance.skill_coverage.${key}`, { via: c.via })
}
</script>

<template>
  <span class="inline-flex flex-wrap gap-1">
    <Badge v-for="c in coverage" :key="c.provider" :color="color(c)" :label="label(c)" :title="title(c)" />
  </span>
</template>

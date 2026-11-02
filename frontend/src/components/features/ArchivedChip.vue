<script setup>
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
</script>

<template>
  <span class="archived-chip" data-testid="feature-archived-chip">{{ t('pipeline.feature_archive.chip') }}</span>
</template>

<style scoped>
.archived-chip {
    display: inline-flex; align-items: center; flex: none;
    border: 1px solid var(--color-border); border-radius: 999px;
    padding: 0 0.4rem; font-size: 11px; line-height: 1.5;
    color: var(--color-fg-muted); background: var(--color-surface-hover);
}
</style>

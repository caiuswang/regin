<script setup>
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'

const { t } = useI18n()

function reload() {
  window.location.reload()
}
</script>

<template>
  <p class="eln" role="status" data-testid="editor-load-notice">
    <span>{{ t('misc.editor_load_notice.message') }}</span>
    <Button variant="link" size="sm" data-testid="editor-load-reload" @click="reload">
      {{ t('misc.editor_load_notice.reload') }}
    </Button>
  </p>
</template>

<style scoped>
.eln {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0;
  padding: 0.5rem 1.25rem; font-size: 12px; color: var(--color-fg-muted);
  border-bottom: 1px solid var(--color-border);
}
</style>

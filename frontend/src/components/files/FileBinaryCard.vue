<script setup>
// The download_only state: metadata and a Download, no content. Shared by
// `binary` and `too_large`.
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import { downloadFile } from './actions'
import { formatBytes } from './source'

const props = defineProps({
  meta: { type: Object, required: true },
  source: { type: Object, required: true },
  lines: { type: Object, default: null },
})

const { t } = useI18n()
const busy = ref(false)
const error = ref('')

async function download() {
  busy.value = true
  error.value = ''
  try {
    await downloadFile(props.source, props.meta.name)
  } catch (err) {
    error.value = err.message || t('misc.file_binary_card.download_failed')
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="fbc" data-testid="file-binary-card" :data-preview="meta.preview">
    <dl class="fbc-meta">
      <dt>{{ t('misc.file_binary_card.name') }}</dt><dd data-testid="file-binary-name">{{ meta.name }}</dd>
      <dt>{{ t('misc.file_binary_card.size') }}</dt><dd data-testid="file-binary-size">{{ formatBytes(meta.size) }}</dd>
      <dt>{{ t('misc.file_binary_card.type') }}</dt><dd data-testid="file-binary-mime">{{ meta.mime }}</dd>
    </dl>
    <p class="fbc-why">
      {{ source.preview
        ? t(`misc.file_viewer.external_${meta.preview}`)
        : meta.preview === 'too_large'
        ? t('misc.file_binary_card.too_large')
        : t('misc.file_binary_card.binary') }}
    </p>
    <div v-if="!source.preview">
      <Button variant="primary" size="sm" :disabled="busy" data-testid="file-binary-download"
              @click="download">{{ t('common.actions.download') }}</Button>
    </div>
    <p v-if="error" class="fbc-error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.fbc { display: flex; flex-direction: column; gap: 0.75rem; padding: 1.25rem; max-width: 36rem; }
.fbc-meta {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 0.3rem 1rem;
  font-size: 13px;
}
.fbc-meta dt { color: var(--color-fg-muted); }
.fbc-meta dd { font-family: var(--font-mono, monospace); overflow-wrap: anywhere; }
.fbc-why { font-size: 13px; color: var(--color-fg-muted); }
.fbc-error { font-size: 12px; color: var(--color-danger); }
</style>

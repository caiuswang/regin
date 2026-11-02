<script setup>
// One non-image attachment: what it is called, how big it is, and the two
// things that can be done with it. A file has no preview (regin never opens
// its bytes), so the card is the whole of its presence on the page.
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import { downloadAttachment } from '../../utils/attachmentDownload.js'
import { fmtBytes } from '../../utils/traceFormatters.js'

const props = defineProps({
  item: { type: Object, required: true },
  removable: { type: Boolean, default: false },
})
const emit = defineEmits(['remove'])
const { t } = useI18n()
const failed = ref('')

async function download() {
  failed.value = ''
  try {
    await downloadAttachment(props.item)
  } catch (e) {
    failed.value = e?.message || t('pipeline.attachment_card.download_failed')
  }
}
</script>

<template>
  <span
    class="afc" :data-idx="item.idx ?? undefined" data-testid="attachment-file-card"
    :title="failed || item.filename"
  >
    <Icon name="file" :size="14" class="afc-icon" />
    <span class="afc-text">
      <span class="afc-name" data-testid="attachment-file-name">{{ item.filename || item.name }}</span>
      <span class="afc-meta">
        <span v-if="item.idx !== null && item.idx !== undefined">{{ t('pipeline.attachment_card.idx', { n: item.idx }) }}</span>
        <span v-if="item.byteSize" data-testid="attachment-file-size">{{ fmtBytes(item.byteSize) }}</span>
      </span>
    </span>
    <Button
      variant="ghost" size="icon" class="afc-act"
      :aria-label="t('pipeline.attachment_card.download', { name: item.filename })"
      data-testid="attachment-download"
      @click="download"
    ><Icon name="arrow-down" :size="13" /></Button>
    <Button
      v-if="removable"
      variant="ghost" size="icon" class="afc-act"
      :aria-label="t('pipeline.attachment_card.remove', { name: item.filename })"
      data-testid="attachment-remove"
      @click="emit('remove', item)"
    >&times;</Button>
  </span>
</template>

<style scoped>
.afc {
    display: inline-flex;
    align-items: center;
    gap: 0.375rem;
    max-width: 16rem;
    min-width: 0;
    padding: 0.25rem 0.25rem 0.25rem 0.5rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    background: var(--color-surface-2);
}
.afc-icon { flex: none; color: var(--color-fg-muted); }
.afc-text { display: flex; flex-direction: column; min-width: 0; }
.afc-name {
    font-size: 0.75rem;
    color: var(--color-fg);
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.afc-meta {
    display: flex;
    gap: 0.375rem;
    font-size: 0.625rem;
    font-family: var(--font-mono, ui-monospace, monospace);
    color: var(--color-fg-faint);
}
.afc-act { flex: none; }
</style>

<script setup>
// The mockups and files a feature carries, and the gesture that adds one.
//
// Its own card rather than a strip inside `FeatureSpec`, because the spec
// renders as prose until somebody presses Edit: an attach control that only
// exists while a textarea is open would hide the attachments from every
// reader of the page, and paste would have nothing to land in.
//
// The list itself belongs to the LEDGER VIEW, not here: the spec editor writes
// `![](image:N)` / `[name](attachment:N)` references against the same attachments, and two composable
// instances would let the reference and the thumbnail disagree about what is
// attached.
//
// The strip itself is the tasks surface's — same three props, same two events.
// Its class and testid names still say `task-image-*`; they are load-bearing
// in the task E2E specs, so the component was left where it was rather than
// renamed under them.
import { useI18n } from 'vue-i18n'
import Card from '../Card.vue'
import TaskImageStrip from '../tasks/TaskImageStrip.vue'
import AttachmentFileCard from '../attachments/AttachmentFileCard.vue'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { IMAGES_ANCHOR } from '../../utils/featureLinks'

const props = defineProps({
  items: { type: Array, default: () => [] },
  busy: { type: Boolean, default: false },
  error: { type: String, default: '' },
  canWrite: { type: Boolean, default: false },
})
const emit = defineEmits(['pick', 'remove'])
const { t } = useI18n()

function onPaste(e) {
  if (!props.canWrite || !attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  emit('pick', e.clipboardData)
}

function onDrop(e) {
  if (!props.canWrite || !attachmentFilesFrom(e.dataTransfer).length) return
  e.preventDefault()
  emit('pick', e.dataTransfer)
}
</script>

<template>
  <!-- The gestures ride the Card, not an inner div: the whole card is the
       drop target, and a plain div carrying a listener reads to the
       convention checker as a clickable surface with no affordance. -->
  <Card
    :id="IMAGES_ANCHOR"
    class="fi-zone"
    data-testid="feature-images"
    @paste="onPaste"
    @dragover.prevent
    @drop="onDrop"
  >
    <h2 class="card-header fi-title">{{ t('misc.feature_images.title') }}</h2>
    <p class="fi-sub">
      {{ t('misc.feature_images.sub') }}
    </p>

    <!-- The empty line is not the strip's `v-else`: an editor with no attachments
         needs both the sentence and the attach control, and chaining them
         hid the sentence from everyone who could act on it. -->
    <p v-if="!items.length" class="fi-empty" data-testid="feature-images-empty">
      {{ t('misc.feature_images.empty') }}
    </p>
    <div v-else-if="!canWrite" class="fi-readonly">
      <template v-for="img in items" :key="img.key">
        <AttachmentFileCard v-if="img.kind === 'file'" :item="img" />
        <img v-else :src="img.url" :alt="img.name" class="fi-thumb">
      </template>
    </div>
    <TaskImageStrip
      v-if="canWrite"
      :items="items"
      :busy="busy"
      :error="error"
      @pick="emit('pick', $event)"
      @remove="emit('remove', $event)"
    />
  </Card>
</template>

<style scoped>
.fi-zone { display: flex; flex-direction: column; gap: 0.35rem; }
.fi-title { font-size: 0.9rem; font-weight: 600; color: var(--color-fg); }
.fi-sub {
    font-size: 11.5px; color: var(--color-fg-subtle);
    margin-bottom: 0.35rem;
}
.fi-readonly { display: flex; flex-wrap: wrap; gap: 0.5rem; min-width: 0; }
.fi-thumb {
    display: block; width: 4.5rem; height: 4.5rem; object-fit: cover;
    border: 1px solid var(--color-border); border-radius: var(--radius-md);
}
.fi-empty { font-size: 0.8125rem; color: var(--color-fg-subtle); }
</style>

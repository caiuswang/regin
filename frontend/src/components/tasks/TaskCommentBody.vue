<script setup>
// One comment's rendered body, with the attachments it was posted with.
//
// `image:N` / `attachment:N` in a comment names that comment's own
// attachments and nothing else — not the task's, not a neighbour's in the same
// thread — because each comment's idx sequence starts at 1. So the lookup
// table handed to `resolveAttachmentRefs` is built from this comment alone. An
// attachment the body does not cite is still the comment's, and is shown
// beneath it.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import MarkdownContent from '../MarkdownContent.vue'
import AttachmentFileCard from '../attachments/AttachmentFileCard.vue'
import { attachmentRefsIn, resolveAttachmentRefs, splitImageRefs } from '../../utils/attachmentRefs'

const props = defineProps({
  comment: { type: Object, required: true },
  project: { type: Number, default: null },
})
const { t } = useI18n()

const items = ref([])
const ready = ref(false)
let generation = 0

function release() {
  for (const item of items.value) if (item.url) URL.revokeObjectURL(item.url)
  items.value = []
}

function itemOf(att, url) {
  return { idx: att.idx, kind: att.kind || 'image', filename: att.filename || '',
           byteSize: att.byte_size || 0, url, path: `/comments/${props.comment.id}/attachments/${att.idx}` }
}

async function fetchOne(att) {
  if (att.kind === 'file') return itemOf(att, '')
  const url = await api.getBlobUrl(`/comments/${props.comment.id}/attachments/${att.idx}`).catch(() => null)
  return url ? itemOf(att, url) : null
}

async function load() {
  generation += 1
  const mine = generation
  release()
  const declared = props.comment.attachments || []
  ready.value = !declared.length
  const got = (await Promise.all(declared.map(fetchOne))).filter(Boolean)
  if (mine !== generation) {
    for (const item of got) if (item.url) URL.revokeObjectURL(item.url)
    return
  }
  items.value = got
  ready.value = true
}

watch(() => [props.comment.id, (props.comment.attachments || []).map((i) => i.idx).join(',')], load,
      { immediate: true })
onBeforeUnmount(() => { generation += 1; release() })

const body = computed(() => props.comment.body || '')
// Until the bytes arrive a cited picture is left out rather than drawn as
// "no longer attached", which is what an unknown idx resolves to.
const shown = computed(() => (ready.value
  ? resolveAttachmentRefs(body.value, items.value)
  : splitImageRefs(body.value).map((part) => part.text ?? '').join('')))
const uncited = computed(() => {
  const cited = attachmentRefsIn(body.value)
  return items.value.filter((item) => !cited.has(item.idx))
})
</script>

<template>
  <div class="tcb">
    <MarkdownContent
      v-if="body"
      class="tcb-text" :markdown="shown" refs :project="project"
    />
    <div v-if="uncited.length" class="tcb-attachments" data-testid="task-comment-attachments">
      <template v-for="item in uncited" :key="item.idx">
        <AttachmentFileCard v-if="item.kind === 'file'" :item="item" />
        <a
          v-else
          :href="item.url" target="_blank" rel="noopener"
          class="tcb-attachment focus-visible:outline-2 focus-visible:outline-offset-2"
          :data-idx="item.idx"
          data-testid="task-comment-attachment"
        ><img :src="item.url" :alt="t('pipeline.task_comment_body.image_alt', { n: item.idx })"></a>
      </template>
    </div>
  </div>
</template>

<style scoped>
.tcb { min-width: 0; }
/* A comment is a row, so its rendered blocks may not add outer space; the
   gap between comments belongs to the row, not to the markdown. */
.tcb-text :deep(> :first-child) { margin-top: 0; }
.tcb-text :deep(> :last-child) { margin-bottom: 0; }
.tcb-text :deep(img) { max-width: 100%; height: auto; border-radius: var(--radius-md); }
.tcb-attachments { display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0.375rem; margin-top: 0.375rem; }
.tcb-attachment {
    display: block; width: 4.5rem; height: 4.5rem; overflow: hidden;
    border: 1px solid var(--color-border); border-radius: var(--radius-md);
}
.tcb-attachment img { width: 100%; height: 100%; object-fit: cover; display: block; }
</style>

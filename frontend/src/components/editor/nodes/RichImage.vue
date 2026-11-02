<script setup>
// An `image` node: an `![](image:N)` drawn from the attachment the host lists
// under that index, so a picture attached after the node was made still
// appears once the host's list catches up.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { NodeViewWrapper, nodeViewProps } from '@tiptap/vue-3'

const props = defineProps(nodeViewProps)
const { t } = useI18n()

const url = computed(() => props.extension.options.resolve(props.node.attrs))
// An `![](image:N)` whose N turned out to be a file: named, not called missing.
const file = computed(() => {
  const item = props.extension.options.item(props.node.attrs)
  return item?.kind === 'file' ? item : null
})
</script>

<template>
  <NodeViewWrapper as="span" class="rich-image" :class="{ 'is-selected': selected }" data-drag-handle>
    <img
      v-if="url" :src="url" :alt="node.attrs.alt" :title="node.attrs.title || undefined"
      :data-idx="node.attrs.idx ?? undefined"
    >
    <span v-else-if="file" class="rich-image-file" :data-idx="node.attrs.idx" data-testid="attachment-chip">{{ file.filename }}</span>
    <span v-else class="rich-image-missing" :data-idx="node.attrs.idx ?? undefined">
      {{ t('misc.rich_image.missing', { idx: node.attrs.idx ?? '' }) }}
    </span>
  </NodeViewWrapper>
</template>

<script setup>
// A Features list row's `⋯` menu: archiving is reachable from the list, not
// only from the feature page's own kebab.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import DropdownMenu from '../ui/DropdownMenu.vue'
import Icon from '../ui/Icon.vue'

const props = defineProps({
  feature: { type: Object, required: true },
})
const emit = defineEmits(['archive', 'unarchive'])
const { t } = useI18n()

const items = computed(() => (props.feature.archive_state === 'archived'
  ? [{ label: t('pipeline.feature_archive.unarchive'), testid: `feature-menu-unarchive-${props.feature.id}`, onSelect: () => emit('unarchive', props.feature) }]
  : [{ label: t('pipeline.feature_archive.action'), testid: `feature-menu-archive-${props.feature.id}`, onSelect: () => emit('archive', props.feature) }]))
</script>

<template>
  <DropdownMenu :items="items" :head="`#${feature.id}`">
    <template #trigger>
      <Button
        variant="ghost"
        size="icon"
        class="frm-trigger"
        :aria-label="t('pipeline.feature_archive.row_menu', { id: feature.id })"
        :data-testid="`feature-menu-${feature.id}`"
      >
        <Icon name="more-horizontal" :size="14" />
      </Button>
    </template>
  </DropdownMenu>
</template>

<style scoped>
.frm-trigger { width: 28px; height: 28px; flex: none; }
</style>

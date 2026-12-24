<script setup>
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'

defineProps({
  nodes: { type: Array, required: true },
  collapsed: { type: Set, required: true },
  selectedId: String,
})
defineEmits(['select', 'toggle'])
const { t } = useI18n()
const label = key => t(`sessions.changes.${key}`)
const status = {
  add: ['A', 'text-success-strong'],
  modify: ['M', 'text-warning-strong'],
  delete: ['D', 'text-danger'],
  move: ['R', 'text-primary'],
  untracked: ['??', 'text-success-strong'],
}
</script>

<template>
  <ul class="min-w-28">
    <li v-for="{ entry, path, name, children } in nodes" :key="entry?.id ?? path">
      <Button v-if="!entry" variant="ghost" size="sm" :aria-label="name"
        class="w-full justify-start px-1" :aria-expanded="!collapsed.has(path)"
        :title="path" data-testid="diff-folder" @click="$emit('toggle', path)">
        <Icon :name="collapsed.has(path) ? 'chevron-right' : 'chevron-down'" :size="14" />
        <Icon name="folder" :size="14" /><span class="truncate">{{ name }}</span>
      </Button>
      <Button v-else variant="ghost" size="sm" :aria-pressed="selectedId === entry.id"
        class="w-full h-auto justify-start text-left px-1 py-1.5" data-testid="diff-entry"
        :title="entry.to ? entry.path + ' → ' + entry.to : entry.path"
        :class="{ 'bg-surface-3 font-semibold text-fg': selectedId === entry.id }"
        @click="$emit('select', entry.id)">
        <span class="w-5 shrink-0 text-center font-mono font-bold" :class="status[entry.op][1]"
          :title="label(entry.op)">{{ status[entry.op][0] }}</span>
        <span class="sr-only">{{ label(entry.op) }}</span>
        <span class="min-w-0">
          <span class="block whitespace-normal [overflow-wrap:anywhere]">{{ name }}<template v-if="entry.to"> → {{ entry.to }}</template></span>
          <span v-if="entry.event?.commit" class="block truncate text-fg-muted">{{ t('sessions.changes.commit', { id: entry.event.commit.slice(0, 8) }) }}</span>
        </span>
      </Button>
      <CodexDiffBranches v-if="children && !collapsed.has(path)" :nodes="children"
        class="ms-3 border-s border-border ps-1" :collapsed="collapsed" :selected-id="selectedId"
        @toggle="$emit('toggle', $event)" @select="$emit('select', $event)" />
    </li>
  </ul>
</template>

<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'

const props = defineProps({
  entries: { type: Array, required: true },
  selectedId: String,
})
defineEmits(['select'])
const tree = defineModel('tree', { type: Boolean, required: true })
const { t } = useI18n()
const label = key => t(`sessions.changes.${key}`)
const status = {
  add: ['A', 'text-success-strong'],
  modify: ['M', 'text-warning-strong'],
  delete: ['D', 'text-danger'],
  move: ['R', 'text-primary'],
  untracked: ['??', 'text-success-strong'],
}
const collapsed = ref(new Set())

watch(tree, enabled => {
  if (!enabled) return
  const selected = props.entries.find(entry => entry.id === props.selectedId)
  for (const path of collapsed.value) {
    if (selected?.path.startsWith(path)) collapsed.value.delete(path)
  }
})

function toggle(path) {
  if (collapsed.value.has(path)) collapsed.value.delete(path)
  else collapsed.value.add(path)
}

const nodes = computed(() => {
  const roots = []
  const folders = new Map()
  for (const entry of props.entries) {
    const segments = tree.value ? entry.path.split('/') : [entry.path]
    const name = segments.pop()
    let path = ''
    let children = roots
    for (const part of segments) {
      path += part + '/'
      if (!folders.has(path)) {
        const node = { path, name: part || '/', children: [] }
        folders.set(path, node)
        children.push(node)
      }
      children = folders.get(path).children
    }
    children.push({ name, entry })
  }
  return roots
})

const rows = computed(() => {
  const visible = []
  function visit(nodes, level) {
    for (const node of nodes) {
      visible.push({ ...node, level })
      if (node.children && !collapsed.value.has(node.path)) visit(node.children, level + 1)
    }
  }
  visit(nodes.value, 0)
  return visible
})
</script>

<template>
  <nav class="min-w-0 overflow-y-auto" :aria-label="label('navigation')">
    <div class="sticky top-0 flex flex-wrap gap-1 bg-surface pb-1">
      <Button v-for="key in ['tree', 'list']" :key="key" size="sm" :data-testid="'diff-' + key"
        :variant="tree === (key === 'tree') ? 'secondary' : 'ghost'"
        :aria-pressed="tree === (key === 'tree')" @click="tree = key === 'tree'">{{ label(key) }}</Button>
    </div>
    <div v-for="{ entry, path, name, level } in rows" :key="entry?.id ?? path"
      :style="{ paddingInlineStart: Math.min(level, 6) * 0.75 + 'rem' }">
      <Button v-if="!entry" variant="ghost" size="sm" :aria-label="name"
        class="w-full justify-start px-1" :aria-expanded="!collapsed.has(path)"
        :title="path" data-testid="diff-folder" @click="toggle(path)">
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
          <span v-else-if="entry.event" class="block truncate text-fg-muted">{{ t('sessions.changes.turn', { id: entry.event.turn_id }) }}</span>
        </span>
      </Button>
    </div>
  </nav>
</template>

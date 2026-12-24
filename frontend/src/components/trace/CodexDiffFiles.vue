<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import CodexDiffBranches from './CodexDiffBranches.vue'

const props = defineProps({
  entries: { type: Array, required: true },
  selectedId: String,
})
defineEmits(['select'])
const tree = defineModel('tree', { type: Boolean, required: true })
const { t } = useI18n()
const label = key => t(`sessions.changes.${key}`)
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

</script>

<template>
  <nav class="min-w-0 overflow-y-auto" :aria-label="label('navigation')">
    <div class="sticky top-0 flex flex-wrap gap-1 bg-surface pb-1">
      <Button v-for="key in ['tree', 'list']" :key="key" size="sm" :data-testid="'diff-' + key"
        :variant="tree === (key === 'tree') ? 'secondary' : 'ghost'"
        :aria-pressed="tree === (key === 'tree')" @click="tree = key === 'tree'">{{ label(key) }}</Button>
    </div>
    <CodexDiffBranches :nodes="nodes" :selected-id="selectedId" :collapsed="collapsed"
      @select="$emit('select', $event)" @toggle="toggle" />
  </nav>
</template>

<script setup>
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps({ span: { type: Object, required: true } })
defineEmits(['activate'])
const { t } = useI18n()
const diffLines = text => text.split(/(?<=\n)/)
const operationLabels = {
  add: () => t('sessions.codex_patch.add'),
  update: () => t('sessions.codex_patch.update'),
  delete: () => t('sessions.codex_patch.delete'),
  move: () => t('sessions.codex_patch.move'),
  unknown: () => t('sessions.codex_patch.unknown'),
}
const open = ref(false)
const attrs = computed(() => props.span.attributes || {})
const files = computed(() => {
  const { file_changes, paths, file_path, tool_input } = attrs.value
  if (Array.isArray(file_changes) && file_changes.length) return file_changes
  const known = [file_path, tool_input?.file_path, ...(Array.isArray(paths) ? paths : []),
    ...(Array.isArray(tool_input?.paths) ? tool_input.paths : [])]
  return [...new Set(known.filter(Boolean))].map(path => ({ path, op: 'unknown' }))
})
const status = computed(() => attrs.value.status || ({
  OK: 'completed', ERROR: 'failed', PENDING: 'inProgress',
}[props.span.status_code] || 'unknown'))
const failed = computed(() => props.span.name === 'tool.failure'
  || props.span.status_code === 'ERROR' || status.value === 'failed')
const statusLabel = computed(() => {
  if (failed.value && !['declined', 'interrupted'].includes(status.value)) {
    return t('sessions.codex_patch.failed')
  }
  return t('sessions.codex_command.' + status.value)
})
const diagnostics = computed(() => {
  const { error, output } = attrs.value
  const lines = [props.span.status_message, error, output].filter(value => typeof value === 'string' && value)
  return [...new Set(lines)].filter(line => !lines.some(other => other !== line && other.includes(line)))
})
</script>

<template>
  <details class="min-w-0 rounded-lg border border-slate-200" data-testid="codex-patch-card"
    @toggle="open = $event.target.open">
    <summary class="cursor-pointer break-words px-2.5 py-1.5 text-xs focus-visible:outline-blue-500"
      @click="$emit('activate', span)">
      <span class="font-semibold text-orange-700">{{ attrs.tool_name || 'apply_patch' }}</span>
      <span class="mx-2 font-mono">{{ files[0]?.path }}</span>
      <span v-if="files.length > 1">+{{ files.length - 1 }}</span>
      <span :class="failed ? 'text-red-700' : 'text-slate-600'">{{ statusLabel }}</span>
    </summary>
    <div v-if="open" class="code-surface rounded-b-lg bg-slate-900 text-xs text-slate-200">
      <pre v-for="diagnostic in diagnostics" :key="diagnostic" class="max-h-64 overflow-auto whitespace-pre-wrap break-words px-3 py-2">{{ diagnostic }}</pre>
      <section v-for="(file, index) in files" :key="index" class="border-t border-slate-700">
        <div class="flex flex-wrap gap-x-2 px-3 py-2">
          <span class="text-orange-300">{{ (operationLabels[file.op] || operationLabels.unknown)() }}</span>
          <span class="break-all font-mono">{{ file.path }}<template v-if="file.to"> → {{ file.to }}</template></span>
        </div>
        <pre v-if="file.diff && status === 'completed' && !failed"
          class="max-h-96 overflow-auto px-3 pb-2 font-mono"><span
            v-for="(line, n) in diffLines(file.diff)" :key="n"
            :class="{ 'text-emerald-300': line.startsWith('+'), 'text-red-300': line.startsWith('-') }"
          >{{ line }}</span></pre>
        <p v-else class="px-3 pb-2 text-slate-300">{{ t('sessions.codex_patch.unavailable') }}</p>
      </section>
      <p v-if="!files.length" class="px-3 py-2">{{ t('sessions.codex_patch.unavailable') }}</p>
    </div>
  </details>
</template>

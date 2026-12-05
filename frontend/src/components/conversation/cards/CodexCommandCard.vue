<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { requestsForTrace } from '../../../composables/useNotificationCenter.js'
import { fmtBytes } from '../../../utils/traceFormatters.js'
import CopyButton from './CopyButton.vue'

const props = defineProps({ span: { type: Object, required: true } })
defineEmits(['activate'])
const { t } = useI18n()
const attrs = computed(() => props.span.attributes || {})
const waiting = computed(() => requestsForTrace(props.span.trace_id).some(({ approval }) => {
  const item = approval?.item
  return item && item.threadId === attrs.value.codex_command_thread_id
    && item.turnId === attrs.value.codex_command_turn_id
    && item.itemId === attrs.value.tool_use_id
    && ['command', 'network'].includes(approval.scope?.kind)
}))
const status = computed(() => {
  if (props.span.status_code === 'PENDING') return waiting.value ? 'waiting' : 'inProgress'
  return attrs.value.status || 'unknown'
})
const statusLabel = computed(() => t(`sessions.codex_command.${status.value}`))
const exitLabel = computed(() => Number.isInteger(attrs.value.exitCode)
  ? t('sessions.codex_command.exit_code', { code: attrs.value.exitCode })
  : t('sessions.codex_command.exit_unknown'))
const sections = computed(() => [
  { label: t('sessions.bash_card.command'), text: attrs.value.command,
    truncated: attrs.value.command_truncated_bytes },
  { label: t('sessions.codex_command.cwd'), text: attrs.value.cwd },
  { label: t('sessions.codex_command.output'), text: attrs.value.stdout,
    truncated: attrs.value.stdout_truncated_bytes },
].filter(({ text }) => text))
</script>

<template>
  <details class="group/command min-w-0 rounded-lg border border-slate-200" data-testid="codex-command-card">
    <summary
      class="flex cursor-pointer flex-wrap items-baseline gap-x-2 px-2.5 py-1.5 text-xs focus-visible:outline-2 focus-visible:outline-blue-500"
      @click="$emit('activate', span)"
    >
      <span class="font-semibold text-slate-600">{{ t('sessions.bash_card.shell') }}</span>
      <span class="min-w-0 flex-1 truncate font-mono">{{ attrs.command_preview || t('sessions.codex_command.command_unknown') }}</span>
      <span :class="status === 'failed' ? 'text-red-700' : 'text-slate-600'" data-testid="codex-command-status">{{ statusLabel }}</span>
      <span aria-hidden="true" class="text-slate-500 group-open/command:rotate-90">▸</span>
    </summary>
    <div class="code-surface rounded-b-lg bg-slate-900">
      <div v-for="section in sections" :key="section.label" class="border-b border-slate-800 px-3 py-2">
        <div class="mb-1 flex flex-wrap items-center gap-2 text-xs text-slate-300">
          <span class="font-semibold">{{ section.label }}</span>
          <span v-if="section.truncated" class="text-amber-300">{{ t('sessions.bash_card.truncated_size', { size: fmtBytes(section.truncated) }) }}</span>
          <CopyButton :text="section.text" />
        </div>
        <pre class="max-h-96 overflow-auto whitespace-pre-wrap break-words font-mono text-xs text-slate-100">{{ section.text }}</pre>
      </div>
      <div v-if="span.status_code !== 'PENDING'" class="px-3 py-2 text-xs text-slate-300">{{ exitLabel }}</div>
    </div>
  </details>
</template>

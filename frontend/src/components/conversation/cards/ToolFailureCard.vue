<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { toolDisplayName } from '../../../utils/traceFormatters.js'
import CopyButton from './CopyButton.vue'

// Tool-failure card: surface tool_name + the input that failed (Bash command
// or file_path) + full error text inline (red tint). The error is capped at
// 16 KB by post_tool_failure.py so it fits without blowing up the row.
const props = defineProps({
  span: { type: Object, required: true },
  selectedSpan: { type: Object, default: null },
})
defineEmits(['activate'])
const { t } = useI18n()
const memoryState = computed(() => props.span.attributes?.memory_approval_state)
const heading = computed(() => memoryState.value
  ? t(`misc.codex_memory.${memoryState.value}`)
  : t('sessions.tool_failure_card.title'))
</script>

<template>
  <div
    class="group rounded-lg border bg-red-50 border-red-200 px-3 py-2.5 cursor-pointer hover:border-red-300 transition-colors"
    :class="selectedSpan && selectedSpan.span_id === span.span_id ? 'event-selected' : ''"
    :data-memory-approval-state="memoryState"
    @click="$emit('activate', span)"
  >
    <div class="flex items-center gap-2 mb-1.5">
      <span class="font-semibold uppercase tracking-wider text-[10px] text-red-700">{{ heading }}</span>
      <span class="font-mono text-[12.5px] text-slate-500">{{ toolDisplayName(span.attributes?.tool_name || 'tool') }}</span>
      <span
        v-if="span.attributes?.is_interrupt"
        class="text-[10px] bg-amber-100 border border-amber-200 text-amber-800 px-1 rounded font-sans"
      >{{ t('sessions.tool_failure_card.user_interrupt') }}</span>
      <CopyButton
        v-if="span.attributes?.error"
        :text="span.attributes.error"
        tint="text-red-600 hover:bg-red-200/60"
      />
    </div>
    <p v-if="memoryState === 'policy_blocked'" class="mb-2 text-sm text-red-900">
      {{ t('misc.codex_memory.retry_on_request') }}
    </p>
    <!-- Both bodies scroll inside the card. 16 KB of captured error (the
         post_tool_failure.py cap) renders ~2000px tall and swallows the rest
         of the turn's spine — one failed Bash pushed every later event off
         screen. The card keeps the feed's vertical rhythm; the full text stays
         reachable by scrolling it, copying it, or opening the span panel. -->
    <!-- Bash failure: show the command with a $ prompt prefix. Falls back to
         command_preview if the full text wasn't captured. -->
    <div
      v-if="span.attributes?.tool_name === 'Bash' && (span.attributes?.command || span.attributes?.command_preview)"
      class="flex items-start gap-2 mb-1.5 text-[12.5px] font-mono"
    >
      <span class="text-emerald-700 font-semibold shrink-0 select-none">$</span>
      <pre class="text-slate-800 whitespace-pre-wrap break-words leading-snug flex-1 min-w-0 max-h-40 overflow-y-auto">{{ span.attributes.command || span.attributes.command_preview }}</pre>
    </div>
    <!-- Non-Bash tools (Edit/Write/Read/etc.) surface file_path. -->
    <div
      v-else-if="span.attributes?.file_path"
      class="text-[12.5px] font-mono text-slate-700 mb-1.5 break-all"
    >{{ span.attributes.file_path }}</div>
    <pre
      v-if="span.attributes?.error"
      class="text-[12.5px] text-red-900 whitespace-pre-wrap break-words font-mono leading-snug max-h-72 overflow-y-auto"
    >{{ span.attributes.error }}</pre>
    <div
      v-else
      class="text-[12.5px] text-red-700/70 italic"
    >{{ t('sessions.tool_failure_card.no_error') }}</div>
  </div>
</template>

<script setup>
import { useI18n } from 'vue-i18n'
import { dotColor, fmtClock, fullLabel } from '../../utils/traceFormatters.js'

defineProps({
  span: { type: Object, required: true },
  standalone: Boolean,
})
const { t } = useI18n()
</script>

<template>
  <template v-if="standalone">
    <span class="inline-block w-1.5 h-1.5 rounded-full shrink-0" :class="dotColor(span.name)"></span>
    <span class="font-mono text-[11px]">{{ fmtClock(span.start_time) }}</span>
    <span class="break-words">{{ fullLabel(span) }}</span>
  </template>
  <span v-if="span.attributes?.codex_call_status && (standalone || span.attributes.codex_call_status !== 'inProgress')"
    class="text-xs text-slate-500">{{ t(`sessions.codex_command.${span.attributes.codex_call_status}`) }}</span>
</template>

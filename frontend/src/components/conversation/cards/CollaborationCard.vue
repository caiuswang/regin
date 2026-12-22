<script setup>
import { collaborationMessage } from '../../../utils/collaborationMessage.js'
import InlineToolRow from './InlineToolRow.vue'

defineProps({
  span: { type: Object, required: true },
  selectedSpan: { type: Object, default: null },
})
defineEmits(['activate'])
</script>

<template>
  <div class="rounded-lg border border-slate-200 px-3 py-2.5 min-w-0" data-testid="collaboration-card">
    <InlineToolRow
      :span="span" :selected-span="selectedSpan"
      @activate="$emit('activate', $event)"
    />
    <div class="font-mono text-[11px] text-slate-500 break-all">
      <span v-if="span.attributes.collaboration_sender">{{ span.attributes.collaboration_sender }} → </span>
      <span>{{ (span.attributes.collaboration_recipients || []).join(', ') }}</span>
      <span v-if="span.attributes.collaboration_activity" class="ml-2">{{ span.attributes.collaboration_activity }}</span>
      <span class="ml-2">{{ span.attributes.status || span.status_code }}</span>
    </div>
    <pre
      v-if="span.attributes.collaboration_operation === 'agent_message' || span.attributes.collaboration_message || span.attributes.collaboration_message_encrypted"
      class="mt-2 text-[13px] text-slate-800 whitespace-pre-wrap break-words font-sans"
    >{{ collaborationMessage(span.attributes) }}</pre>
  </div>
</template>

<script setup>
import CollaborationBody from '../../CollaborationBody.vue'
import InlineToolRow from './InlineToolRow.vue'

defineProps({
  span: { type: Object, required: true },
  traceId: { type: String, default: '' },
  sessionCwd: { type: String, default: '' },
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
    <CollaborationBody :span="span" :trace-id="traceId" :session-cwd="sessionCwd" />
  </div>
</template>

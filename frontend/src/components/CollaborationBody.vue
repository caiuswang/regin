<script setup>
import { computed } from 'vue'
import { collaborationLetter } from '../utils/collaborationMessage.js'
import MarkdownContent from './MarkdownContent.vue'

const props = defineProps({
  span: { type: Object, required: true },
  traceId: { type: String, default: '' },
  sessionCwd: { type: String, default: '' },
})
const letter = computed(() => collaborationLetter(props.span.attributes))
</script>

<template>
  <div class="min-w-0 space-y-2 text-[13px] break-words">
    <div class="font-mono text-[11px] text-slate-500 break-all">
      <span v-if="letter.messageType" class="mr-2 font-semibold">{{ letter.messageType }}</span>
      <span v-if="span.attributes.collaboration_sender">{{ span.attributes.collaboration_sender }} → </span>
      <span>{{ (span.attributes.collaboration_recipients || []).join(', ') }}</span>
      <span v-if="span.attributes.collaboration_activity" class="ml-2">{{ span.attributes.collaboration_activity }}</span>
      <span class="ml-2">{{ span.attributes.status || span.status_code }}</span>
    </div>
    <template v-for="(part, index) in letter.parts" :key="index">
      <MarkdownContent
        v-if="part.kind === 'text' && span.attributes.collaboration_operation === 'agent_message'"
        :markdown="part.text" :session-id="span.trace_id || traceId" :session-cwd="sessionCwd"
      />
      <div v-else class="whitespace-pre-wrap">{{ part.text }}</div>
    </template>
  </div>
</template>

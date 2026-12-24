<script setup>
import { computed, ref } from 'vue'
import CodexPatchBody from '../../CodexPatchBody.vue'
import { codexPatch } from '../../../utils/codexPatch.js'

const props = defineProps({ span: { type: Object, required: true } })
defineEmits(['activate'])
const open = ref(false)
const patch = computed(() => codexPatch(props.span))
</script>

<template>
  <details class="min-w-0 rounded-lg border border-slate-200" data-testid="codex-patch-card"
    @toggle="open = $event.target.open">
    <summary class="cursor-pointer break-words px-2.5 py-1.5 text-xs focus-visible:outline-blue-500"
      @click="$emit('activate', span)">
      <span class="font-semibold text-orange-700">{{ span.attributes?.tool_name || 'apply_patch' }}</span>
      <span class="mx-2 font-mono">{{ patch.files[0]?.path }}</span>
      <span v-if="patch.files.length > 1">+{{ patch.files.length - 1 }}</span>
      <span :class="patch.failed ? 'text-red-700' : 'text-slate-600'">{{ patch.statusLabel }}</span>
    </summary>
    <CodexPatchBody v-if="open" :patch="patch" />
  </details>
</template>

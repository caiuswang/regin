<script setup>
import { nextTick, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { getTraceScroller } from '../../utils/traceScroller'
import Dialog from '../ui/Dialog.vue'
import CodexDiffReview from './CodexDiffReview.vue'

defineProps({ traceId: { type: String, required: true } })
const emit = defineEmits(['close'])
const reader = getTraceScroller()
const position = reader.scrollTop

function close() {
  emit('close')
  nextTick(() => { reader.scrollTop = position })
}

const { t } = useI18n()
const label = (key, params) => t(`sessions.changes.${key}`, params)
const scope = ref('workspace')
</script>

<template>
  <Dialog open wide :title="label('title')" :description="label(scope + '_hint')"
    data-testid="diff-panel" @open-auto-focus="$event.target.focus()"
    @keydown.esc.stop.prevent="close()" @update:open="!$event && close()">
    <CodexDiffReview v-model:scope="scope" :trace-id="traceId" />
  </Dialog>
</template>

<script setup>
// The viewed session's pending requests — banner-silenced ones included —
// rendered outside the collapsible header details and above every reader
// mode, so a parked agent is answerable from its own detail page.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import SessionInlineRequest from './SessionInlineRequest.vue'
import { useNotificationCenter } from '../../composables/useNotificationCenter'

const props = defineProps({
  traceId: { type: String, default: '' },
})

const { t } = useI18n()
const { requestsForTrace } = useNotificationCenter()

const requests = computed(() => requestsForTrace(props.traceId))

// Version included: a re-prompt under the same key is a different request,
// and must remount rather than inherit the previous form's phase.
function requestKey(row) {
  return `${row.trace_id}::${row.msg_key}::${row.version || 1}`
}
</script>

<template>
  <section
    v-if="requests.length"
    class="inline-requests"
    data-testid="inline-requests"
    :aria-label="t('misc.inline_requests.region_aria')"
  >
    <h2 class="inline-requests-heading">{{ t('misc.inline_requests.heading') }}</h2>
    <SessionInlineRequest v-for="row in requests" :key="requestKey(row)" :row="row" />
  </section>
</template>

<style scoped>
.inline-requests {
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  margin-bottom: 0.75rem;
  padding: 0.75rem;
  border-radius: 0.875rem;
  background: var(--color-amber-50);
  /* Bounded so a long multi-question ask cannot push the reader off screen
     in the bounded desktop layout; it scrolls in its own box instead. */
  max-height: 50vh;
  overflow-y: auto;
}

.inline-requests-heading {
  margin: 0;
  font-size: 0.8rem;
  font-weight: 700;
  color: var(--color-warning-strong);
}
</style>

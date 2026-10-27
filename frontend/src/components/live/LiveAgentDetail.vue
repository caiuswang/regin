<script setup>
// Curated agent-detail sheet body, sourced purely from the ROSTER entry
// (never the loaded tail) — the prompt text, start clock, and status/
// duration all resolve even when the agent's start span sits outside the
// paginated window. Opened from the chevron on every agents-panel row.
import { useI18n } from 'vue-i18n'
import { computed } from 'vue'
import { agentStatusLabel } from '../../utils/liveRows.js'
import { useAgentElapsed } from '../../composables/useAgentElapsed.js'

const props = defineProps({
  agent: { type: Object, default: null },
  serverNow: { type: String, default: '' },
  serverNowAt: { type: Number, default: 0 },
})

const { t } = useI18n()
const elapsed = useAgentElapsed(
  () => props.agent?.startTime,
  () => props.serverNow,
  () => props.serverNowAt,
  () => props.agent?.running,
)

const statusLine = computed(() => (props.agent
  ? agentStatusLabel(props.agent, elapsed.value)
  : ''))
</script>

<template>
  <div v-if="agent" class="live-agent-detail" data-testid="live-agent-detail">
    <dl class="live-attrs">
      <dt>{{ t('sessions.live_agent_detail.agent') }}</dt>
      <dd>{{ agent.agentType }}</dd>
      <dt>{{ t('sessions.live_agent_detail.started') }}</dt>
      <dd>{{ agent.startClock || '—' }}</dd>
      <dt>{{ t('sessions.live_agent_detail.status') }}</dt>
      <dd>{{ statusLine }}</dd>
    </dl>
    <p
      class="live-agent-detail-prompt"
      :class="{ 'live-agent-detail-empty': !agent.promptPreview }"
    >{{ agent.promptPreview || t('sessions.live_agent_detail.no_prompt') }}</p>
  </div>
</template>

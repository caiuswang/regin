<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { useNotificationCenter } from '../../composables/useNotificationCenter'
import Button from '../ui/Button.vue'

const props = defineProps({ row: { type: Object, required: true } })

const { t } = useI18n()
const { approvalSending, decideBlocker } = useNotificationCenter()
const approval = computed(() => props.row.message_approval)
const message = computed(() => approval.value?.details || props.row.terminal_details)
const tool = computed(() => approval.value?.tool || props.row.tool_name)
const sending = computed(() => approval.value?.state === 'sending' || approvalSending(props.row))
const canDecide = computed(() => ['admin', 'editor'].includes(api.getStoredUser()?.role))
const decisions = computed(() => canDecide.value
  ? (approval.value?.decision_options || []).filter(decision => ['allow_once', 'cancel'].includes(decision))
  : [])
</script>

<template>
  <div class="codex-message" data-testid="codex-message-request">
    <div class="message-title">{{ row.title }}</div>
    <p v-if="approval ? message.message : row.header" class="message-body">{{ approval ? message.message : row.header }}</p>

    <dl class="message-details">
      <dt>{{ t('misc.blocker_popout.message_tool') }}</dt>
      <dd><code>{{ tool }}</code></dd>
      <template v-if="message?.operation">
        <dt>{{ t('misc.codex_memory.operation') }}</dt>
        <dd>{{ t(`misc.codex_memory.${message.operation}`) }}</dd>
      </template>
      <template v-if="message?.operation === 'read' && tool !== 'memory_read'">
        <dt>{{ t('misc.codex_memory.scope') }}</dt>
        <dd>{{ message.scope || t('misc.codex_memory.default_scope') }}</dd>
      </template>
      <template v-if="message?.operation === 'replace_lesson'">
        <dt>{{ t('misc.codex_memory.replacement') }}</dt>
        <dd><code>{{ message.supersedes }}</code></dd>
      </template>
      <template v-if="message?.key">
        <dt>{{ t('misc.blocker_popout.message_key') }}</dt>
        <dd><code>{{ message.key }}</code></dd>
      </template>
      <template v-if="message?.links?.length">
        <dt>{{ t('misc.blocker_popout.message_links') }}</dt>
        <dd>
          <ul class="message-links">
            <li v-for="(link, index) in message.links" :key="index"><code>{{ link }}</code></li>
          </ul>
        </dd>
      </template>
    </dl>

    <p v-if="row.terminal_only" class="message-note">{{ t('misc.blocker_popout.answer_in_terminal') }}</p>
    <p v-else-if="sending" class="message-note" role="status">{{ t('misc.blocker_popout.awaiting_codex') }}</p>
    <p v-else-if="!canDecide" class="message-note">{{ t('misc.blocker_popout.editor_required') }}</p>
    <div v-else-if="decisions.length" class="message-decision">
      <p class="message-note">{{ t('misc.blocker_popout.message_scope') }}</p>
      <div class="message-buttons">
        <Button
          v-for="decision in decisions"
          :key="decision"
          size="sm"
          :variant="decision === 'allow_once' ? 'primary' : 'ghost'"
          @click="decideBlocker(row, decision)"
        >{{ t(decision === 'allow_once' ? 'misc.blocker_popout.allow_once' : 'common.actions.cancel') }}</Button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.codex-message {
  display: grid;
  gap: 0.75rem;
  min-width: 0;
  color: var(--color-fg);
  font-size: 0.875rem;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.message-title { font-weight: 700; }
.message-body { white-space: pre-wrap; }

p, dl, dd, ul {
  margin: 0;
}

.message-details {
  display: grid;
  grid-template-columns: minmax(5.5rem, max-content) minmax(0, 1fr);
  gap: 0.25rem 0.75rem;
  align-items: baseline;
  font-size: 0.8125rem;
}

.message-details dt { color: var(--color-fg-muted); }

.message-links {
  padding: 0;
  list-style: none;
}

.message-decision {
  display: grid;
  gap: 0.5rem;
}

.message-note { color: var(--color-fg-muted); }

.message-buttons {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem;
}
</style>

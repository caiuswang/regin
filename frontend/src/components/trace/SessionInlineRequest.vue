<script setup>
// One pending request of the viewed session, answerable in place. Delivery is
// the notification centre's — the same endpoints, payloads and retire rules
// as the banner pop-out — so a request answered here, there, in another tab
// or in /live retires on every surface by its (trace_id, msg_key, version).
//
// The form leaves only when the request leaves the shared list: on a
// delivered answer, or on an authoritative resolve from anywhere. A click on
// Submit retires nothing by itself.
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import BlockerActions from '../notifications/BlockerActions.vue'
import BlockerAnswer from '../notifications/BlockerAnswer.vue'
import CodexMessageRequest from '../notifications/CodexMessageRequest.vue'
import { useNotificationCenter } from '../../composables/useNotificationCenter'
import { askQuestions, isAnswered } from '../../utils/blockerAsk'

const props = defineProps({
  row: { type: Object, required: true },
})

const emit = defineEmits(['answered'])
const { t } = useI18n()
const router = useRouter()
const { answersFor, answerBlockerStaged } = useNotificationCenter()

const phase = ref('ready')
const detail = ref('')

const sending = computed(() => phase.value === 'sending')
const canAnswer = computed(() => props.row.answerable === 'question')
const canDecide = computed(() => props.row.answerable === 'decision')
const isQuestion = computed(() => props.row.kind === 'question')
const questions = computed(() => askQuestions(props.row))
const staged = computed(() => answersFor(props.row, 'inline'))
const complete = computed(
  () => questions.value.every((_, at) => isAnswered(staged.value[at])))
const submitLabel = computed(() => (questions.value.length > 1
  ? t('misc.inline_requests.submit_n', { n: questions.value.length })
  : t('misc.inline_requests.submit')))

const kindLabel = computed(() => {
  if (props.row.terminal_only || props.row.message_approval) return t('misc.blocker_popout.message_request')
  if (props.row.approval) return t('misc.codex_approval.heading')
  if (props.row.kind === 'question') return t('misc.inline_requests.kind_question')
  if (props.row.kind === 'plan') return t('misc.inline_requests.kind_plan')
  return t('misc.inline_requests.kind_permission')
})
const action = computed(() => [props.row.tool_name, props.row.requested_permission]
  .filter(Boolean).join(' · '))
const prose = computed(() => {
  const body = (props.row.body || '').trim()
  return body && body !== (props.row.question || '').trim() ? body : ''
})

// The server decides `answerable`; this only names WHY it said null, from the
// same two facts its `_answerable` gate reads.
const unavailableReason = computed(() => {
  if (isQuestion.value) {
    return props.row.bridge_reachable
      ? t('misc.inline_requests.reason_no_options')
      : t('misc.inline_requests.reason_no_channel')
  }
  return props.row.sdk_owned
    ? t('misc.inline_requests.reason_no_channel')
    : t('misc.inline_requests.reason_not_owned')
})

function openLive() {
  router.push(`/live/${encodeURIComponent(props.row.trace_id)}`)
}

async function submit() {
  if (!canAnswer.value || sending.value || !complete.value) return
  phase.value = 'sending'
  detail.value = ''
  const res = await answerBlockerStaged(props.row, staged.value)
  if (res.delivered) {
    emit('answered')
    return
  }
  phase.value = 'failed'
  detail.value = res.detail || t('misc.blocker_actions.send_failed')
}
</script>

<template>
  <article
    class="inline-request"
    data-testid="inline-request"
    :data-kind="row.kind"
    :data-answerable="row.answerable || 'none'"
  >
    <header class="inline-request-head">
      <span class="inline-request-dot" aria-hidden="true" />
      <span class="inline-request-kind">{{ kindLabel }}</span>
      <span v-if="row.dismissed" class="inline-request-silenced">{{ t('misc.inline_requests.silenced') }}</span>
    </header>

    <BlockerAnswer
      v-if="canAnswer"
      :row="row"
      surface="inline"
      :disabled="sending"
    />

    <BlockerActions v-else-if="row.approval" :row="row" :show-live="false" />

    <CodexMessageRequest v-else-if="row.terminal_only || row.message_approval" :row="row" />

    <template v-else-if="canDecide">
      <div class="inline-request-question">{{ row.question || row.title }}</div>
      <p v-if="row.header" class="inline-request-context">{{ row.header }}</p>
      <p v-if="action" class="inline-request-action" data-testid="inline-request-action">
        <span class="inline-request-label">{{ t('misc.inline_requests.action') }}</span>
        <code>{{ action }}</code>
      </p>
      <pre v-if="prose" class="inline-request-prose">{{ prose }}</pre>
      <BlockerActions :row="row" :show-live="false" />
    </template>

    <!-- No channel: every question and its options as context, never as
         controls, plus the one action that is real — answering in /live. -->
    <template v-else>
      <template v-if="isQuestion">
        <div v-for="(each, qi) in questions" :key="qi" class="inline-request-readonly">
          <div class="inline-request-question">{{ each.question || row.title }}</div>
          <p v-if="each.header" class="inline-request-context">{{ each.header }}</p>
          <ol class="inline-request-chips">
            <li v-for="(option, oi) in each.options || []" :key="oi" class="inline-request-chip">{{ option.label }}</li>
          </ol>
        </div>
      </template>
      <template v-else>
        <div class="inline-request-question">{{ row.question || row.title }}</div>
        <p v-if="action" class="inline-request-action" data-testid="inline-request-action">
          <span class="inline-request-label">{{ t('misc.inline_requests.action') }}</span>
          <code>{{ action }}</code>
        </p>
        <pre v-if="prose" class="inline-request-prose">{{ prose }}</pre>
      </template>
      <p class="inline-request-reason" data-testid="inline-request-reason">
        <strong>{{ t('misc.inline_requests.unavailable') }}.</strong> {{ unavailableReason }}
      </p>
      <div class="inline-request-foot">
        <Button size="sm" variant="ghost" @click="openLive">{{ t('misc.blocker_actions.open_live') }}</Button>
      </div>
    </template>

    <div v-if="canAnswer" class="inline-request-foot">
      <Button
        size="sm"
        variant="primary"
        :disabled="!complete || sending"
        data-testid="inline-request-submit"
        @click="submit"
      >{{ sending ? t('common.status.sending') : submitLabel }}</Button>
    </div>

    <p v-if="phase === 'failed'" class="inline-request-failed" role="alert" data-testid="inline-request-error">
      {{ t('misc.inline_requests.not_delivered', { detail }) }}
    </p>
  </article>
</template>

<style scoped>
.inline-request {
  display: flex;
  flex-direction: column;
  gap: 0.7rem;
  padding: 0.85rem 1rem;
  border: 1px solid var(--color-amber-300);
  border-radius: 0.75rem;
  background: var(--color-surface);
}

.inline-request-head {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}

.inline-request-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--color-danger);
}

.inline-request-kind {
  font-size: 0.7rem;
  font-weight: 700;
  letter-spacing: 0.04em;
  text-transform: uppercase;
  color: var(--color-warning-strong);
}

.inline-request-silenced {
  font-size: 0.7rem;
  color: var(--color-fg-muted);
}

.inline-request-question {
  font-size: 0.95rem;
  font-weight: 700;
  line-height: 1.45;
  color: var(--color-fg);
  white-space: pre-line;
}

.inline-request-context,
.inline-request-action,
.inline-request-reason {
  margin: 0;
  font-size: 0.8rem;
  line-height: 1.55;
  color: var(--color-fg-muted);
}

.inline-request-label {
  margin-inline-end: 0.4rem;
  font-weight: 600;
}

.inline-request-action code {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: var(--color-fg);
  overflow-wrap: anywhere;
}

/* Agent-authored prose: scrolls in its own box rather than growing the card. */
.inline-request-prose {
  margin: 0;
  max-height: 10rem;
  overflow: auto;
  padding: 0.5rem 0.65rem;
  border: 1px solid var(--color-border);
  border-radius: 0.5rem;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.72rem;
  line-height: 1.5;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.inline-request-readonly {
  display: flex;
  flex-direction: column;
  gap: 0.35rem;
}

.inline-request-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 0.4rem;
  margin: 0;
  padding: 0;
  list-style: none;
}

.inline-request-chip {
  font-size: 0.78rem;
  color: var(--color-fg);
  border: 1px solid var(--color-amber-300);
  border-radius: 0.5rem;
  padding: 0.25rem 0.6rem;
}

.inline-request-foot {
  display: flex;
  justify-content: flex-end;
}

.inline-request-failed {
  margin: 0;
  font-size: 0.75rem;
  color: var(--color-danger);
}
</style>

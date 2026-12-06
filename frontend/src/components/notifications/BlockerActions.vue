<script setup>
// What the operator can DO about a parked agent, from whatever page they are
// on. The options are the span's own (`blockers._options_of`), so the index
// sent back is the one the bridge will actually select — the previous banner
// re-parsed them out of the card's prose, which could only ever be shown, not
// clicked.
//
// Three shapes, decided by the server (`answerable`):
//   question → the listed options, one tap each (a pick is reversible in
//              conversation; making the operator confirm twice for a question
//              is the friction that sent them to /live in the first place).
//              A MULTI-select ask is excluded: one tap cannot express a set,
//              and the single Enter it sends only TICKS a box on that widget —
//              the walk never reaches Submit, so the agent stays parked while
//              a `delivered: true` retires the card. Those are staged and sent
//              from the answer surface (BlockerAnswer / LiveQaAnswer).
//   decision → allow/deny behind a stage→confirm gate. NOT one tap: this one
//              runs a shell command on the agent's machine, and LiveQaDecision
//              gates it for the same reason.
//   null     → read-only. No channel reaches this session, so the options are
//              shown as text and the only real action is opening /live.
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import CodexApprovalScope from './CodexApprovalScope.vue'
import api from '../../api'
import { useNotificationCenter } from '../../composables/useNotificationCenter'
import { askQuestions } from '../../utils/blockerAsk'

const props = defineProps({
  row: { type: Object, required: true },
  compact: { type: Boolean, default: false },
  // The pop-out's footer owns the escape hatch for every shape, so it turns
  // this off rather than rendering a second identical button beside its own.
  showLive: { type: Boolean, default: true },
})

const router = useRouter()
const { t } = useI18n()
const { answerBlocker, decideBlocker, approvalSending } = useNotificationCenter()

const phase = ref('ready')
const detail = ref('')
const staged = ref('')

const sending = computed(() => phase.value === 'sending' || approvalSending(props.row))
const isPlan = computed(() => props.row.kind === 'plan')
const multiSelect = computed(
  () => askQuestions(props.row).some(question => question.multiSelect))
const canAnswer = computed(
  () => props.row.answerable === 'question' && !multiSelect.value)
const canDecide = computed(() => props.row.answerable === 'decision')
const options = computed(() => props.row.options || [])
const decisionOptions = computed(() => {
  if (!props.row.approval) return ['allow', 'deny']
  return api.getStoredUser()?.role === 'viewer' ? [] : props.row.decision_options
})
const stagedDecision = computed(() => decisionOptions.value.includes(staged.value) ? staged.value : '')

const allowLabel = computed(() => (isPlan.value ? t('misc.blocker_actions.approve_plan') : t('misc.blocker_actions.allow')))
const denyLabel = computed(() => (isPlan.value ? t('misc.blocker_actions.reject_plan') : t('misc.blocker_actions.deny')))

function openLive() {
  const traceId = props.row.trace_id
  router.push(traceId ? `/live/${encodeURIComponent(traceId)}` : '/live')
}

async function send(run) {
  if (sending.value) return
  phase.value = 'sending'
  detail.value = ''
  const res = await run()
  if (res.delivered) return // the row is retired; this component unmounts
  phase.value = 'failed'
  detail.value = res.detail || t('misc.blocker_actions.send_failed')
  staged.value = ''
}

function pick(option) {
  if (!canAnswer.value) return
  send(() => answerBlocker(props.row, option))
}

function confirmDecision() {
  const behavior = stagedDecision.value
  if (!behavior) return
  send(() => decideBlocker(props.row, behavior))
}
</script>

<template>
  <CodexApprovalScope v-if="row.approval" :approval="row.approval" />
  <div class="blocker-actions" :class="{ 'blocker-actions-compact': compact, 'blocker-actions-approval': row.approval }">
    <!-- Answerable question: the span's options, verbatim and in its order. -->
    <template v-if="canAnswer">
      <Button
        v-for="option in options"
        :key="option.index"
        size="sm"
        variant="secondary"
        class="blocker-opt-btn"
        :disabled="sending"
        :title="option.description || option.label"
        @click="pick(option)"
      >
        {{ option.label }}
      </Button>
    </template>

    <!-- Allow / deny: staged, then confirmed. -->
    <template v-else-if="canDecide">
      <template v-if="!stagedDecision">
        <Button v-if="decisionOptions.includes('allow')" size="sm" variant="primary"
                :disabled="sending" @click="staged = 'allow'">
          {{ allowLabel }}
        </Button>
        <Button v-if="decisionOptions.includes('deny')" size="sm" variant="secondary"
                :disabled="sending" @click="staged = 'deny'">
          {{ denyLabel }}
        </Button>
      </template>
      <template v-else>
        <span class="blocker-confirm-q">
          {{ t('misc.blocker_actions.sure', { label: staged === 'allow' ? allowLabel : denyLabel }) }}
        </span>
        <Button size="sm" variant="primary" :disabled="sending" @click="confirmDecision">
          {{ sending ? t('common.status.sending') : t('common.actions.confirm') }}
        </Button>
        <Button size="sm" variant="ghost" :disabled="sending" @click="staged = ''">
          {{ t('common.actions.cancel') }}
        </Button>
      </template>
    </template>

    <!-- No channel reaches this session: the options are context, not controls. -->
    <template v-else>
      <!-- Keyed on position, not `option.index`: a prose-recovered option has
           no index (it is `null` for every one of them), and a list of
           duplicate keys mis-patches on update. -->
      <span v-for="(option, at) in options" :key="at" class="blocker-opt-chip">
        {{ option.label }}
      </span>
    </template>

    <Button
      v-if="showLive"
      size="sm"
      variant="ghost"
      class="blocker-open-live"
      @click="openLive"
    >
      {{ t('misc.blocker_actions.open_live') }}
    </Button>
  </div>

  <p v-if="phase === 'failed' && !row.approval" class="blocker-send-failed" role="status">
    {{ t('misc.blocker_actions.not_delivered', { detail }) }}
  </p>
</template>

<style scoped>
.blocker-actions {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex-wrap: wrap;
}

.blocker-actions-compact { gap: 0.4rem; }

.blocker-actions-approval:not(:empty) {
  justify-content: flex-end;
  padding-block-start: 0.75rem;
  border-block-start: 1px solid var(--color-border);
}

.blocker-actions-approval > button {
  min-height: 2.5rem;
}

/* The mock's white pills: the card's own wash is the alert, so a filled
   button on top of it would compete with the banner rather than read as a
   choice inside it. */
.blocker-opt-btn {
  background: var(--color-surface);
  border-color: var(--color-amber-300);
  font-weight: 600;
}

.blocker-opt-btn:hover:not(:disabled) {
  background: var(--color-amber-50);
  border-color: var(--color-amber-500);
}

.blocker-opt-chip {
  font-size: 0.8rem;
  color: var(--color-fg);
  background: var(--color-surface);
  border: 1px solid var(--color-amber-300);
  border-radius: 0.5rem;
  padding: 0.35rem 0.65rem;
}

.blocker-confirm-q {
  font-size: 0.8rem;
  font-weight: 700;
  color: var(--color-fg);
}

/* Pushed to the trailing edge so the real answers own the leading edge —
   the escape hatch should not be the first thing the eye lands on. */
.blocker-open-live {
  margin-inline-start: auto;
  color: var(--color-fg-muted);
}

.blocker-send-failed {
  margin: 0.5rem 0 0;
  font-size: 0.75rem;
  color: var(--color-danger);
}
</style>

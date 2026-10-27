<script setup>
// Decide surface for a pending permission/plan request, split by tier:
//
// - `sdkOwned`: Allow/Deny(+reason) for a call a regin-owned session parked —
//   the tier's own capability, since `can_use_tool` keeps the call open
//   until this POST resolves it. Unchanged from before the tmux tier existed.
// - tmux-observed (`!sdkOwned`): there is no typed channel, only a keystroke
//   into whatever widget is on screen, so the operator picks by POSITION —
//   from `tmuxOptions` when the request's hook payload carried real
//   suggestions, or from a fresh `bridge-menu` read (`tmuxLive`) when it
//   didn't (ExitPlanMode today; see `lib/agent_bridge/menu_parse.py`). Either
//   way the actual drive re-validates against the live pane server-side —
//   this UI never assumes a pick will land.
// - held (`heldCard`): regin-permit holds the call open in `tool.check`, so
//   it is decided like the SDK tier — Allow/Deny, POSTed with its
//   `tool_use_id`. The card only claims a hold; `live-state.mod_held` says
//   whether it still stands, and one that ended (released, the hold process
//   gone) has handed the call to the native dialog, i.e. the tmux branch.
//
// Same two-step select→confirm gate throughout: a mis-tap here can run a
// shell command, or auto-accept a plan's edits, on the live agent's machine.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import LiveQaGrowInput from './LiveQaGrowInput.vue'

const props = defineProps({
  sessionId: { type: String, required: true },
  kind: { type: String, default: 'tool' },
  // Names which parked call this decides (SDK tier only): a gated session
  // can be blocked on several at once (one assistant message, several tool
  // calls), and the card the operator tapped is not necessarily the oldest.
  toolUseId: { type: String, default: '' },
  sdkOwned: { type: Boolean, default: false },
  // Real per-option labels from the request's own span attrs (structured —
  // hook-captured `permission_suggestions`). `< 2` means the request carried
  // none, so the tmux branch falls back to a live pane read instead.
  tmuxOptions: { type: Array, default: () => [] },
  // Fetch a live-parsed menu on mount when `tmuxOptions` has no usable data.
  tmuxLive: { type: Boolean, default: false },
  // False when no pane reaches the session: a card whose hold has ended can
  // then only be answered in the terminal.
  tmuxReachable: { type: Boolean, default: true },
  heldCard: { type: Boolean, default: false },
})
const emit = defineEmits(['decided'])
const { t } = useI18n()

const phase = ref('ready')
const detail = ref('')
const sending = computed(() => phase.value === 'sending')

const holdState = ref(props.heldCard && !props.sdkOwned && props.toolUseId
  ? 'probing' : 'none')
const typed = computed(() => props.sdkOwned || holdState.value === 'held')

// ── SDK-owned or held: Allow/Deny + optional reason ──────
const staged = ref('')
const reason = ref('')
const isPlan = computed(() => props.kind === 'plan')

const allowLabel = computed(() => (isPlan.value
  ? t('sessions.live_qa_decision.approve_plan') : t('sessions.live_qa_decision.allow')))
const denyLabel = computed(() => (isPlan.value
  ? t('sessions.live_qa_decision.reject_plan') : t('sessions.live_qa_decision.deny')))
const stagedLabel = computed(() => (staged.value === 'allow'
  ? allowLabel.value : denyLabel.value))

function stage(behavior) {
  if (sending.value) return
  staged.value = behavior
  reason.value = ''
}

function reset() {
  staged.value = ''
  reason.value = ''
  if (!sending.value) { phase.value = 'ready'; detail.value = '' }
}

function payload() {
  const note = reason.value.trim()
  return {
    behavior: staged.value,
    reason: note || undefined,
    tool_use_id: props.toolUseId || undefined,
  }
}

async function confirm() {
  if (!staged.value || sending.value) return
  phase.value = 'sending'
  detail.value = ''
  let res = null
  try {
    res = await api.post(`/sessions/${props.sessionId}/bridge-decide`, payload())
  } catch { res = null }
  if (res && res.delivered) {
    emit('decided')
  } else {
    phase.value = 'failed'
    detail.value = res?.detail || res?.msg || t('sessions.live_qa_answer.send_failed')
  }
}

// ── tmux-observed: pick by position, structured or live-parsed ──
const usingLive = computed(() => props.tmuxOptions.length < 2)
const liveOptions = ref([])
const menuState = ref(usingLive.value
  ? (props.tmuxLive ? 'loading' : 'unavailable') : 'ready')
const menuDetail = ref('')
const pickOptions = computed(() => (usingLive.value
  ? liveOptions.value : props.tmuxOptions.map(o => o.label)))
const pickStaged = ref(null)

async function probeHold() {
  let state = null
  try {
    state = await api.get(`/sessions/${props.sessionId}/live-state`)
  } catch { state = null }
  const held = (state?.mod_held || []).some(h => h.tool_use_id === props.toolUseId)
  holdState.value = held ? 'held' : 'none'
}

onMounted(async () => {
  if (holdState.value === 'probing') await probeHold()
  if (typed.value) return
  if (!props.tmuxReachable) {
    menuState.value = 'unavailable'
    return
  }
  if (!usingLive.value || !props.tmuxLive) return
  let res = null
  try {
    res = await api.get(`/sessions/${props.sessionId}/bridge-menu`)
  } catch { res = null }
  const options = res && res.parsed ? (res.options || []) : []
  if (options.length >= 2) {
    liveOptions.value = options
    menuState.value = 'ready'
  } else {
    menuState.value = 'unavailable'
    menuDetail.value = (res && res.detail) || ''
  }
})

function stagePick(oi) {
  if (sending.value) return
  pickStaged.value = oi
}

function resetPick() {
  pickStaged.value = null
  if (!sending.value) { phase.value = 'ready'; detail.value = '' }
}

async function confirmPick() {
  if (pickStaged.value === null || sending.value) return
  phase.value = 'sending'
  detail.value = ''
  let res = null
  try {
    res = await api.post(`/sessions/${props.sessionId}/bridge-decide`, {
      option_index: pickStaged.value,
      label: pickOptions.value[pickStaged.value],
      live: usingLive.value || undefined,
    })
  } catch { res = null }
  if (res && res.delivered) {
    emit('decided')
  } else {
    phase.value = 'failed'
    detail.value = res?.detail || res?.msg || t('sessions.live_qa_answer.send_failed')
  }
}
</script>

<template>
  <p v-if="holdState === 'probing'" class="live-qa-answer-meta"
     data-testid="live-qa-decide-loading">
    {{ t('sessions.live_qa_decision.checking_hold') }}
  </p>

  <div v-else-if="typed" data-testid="live-qa-decision">
    <div class="live-qa-verbs">
      <Button
        variant="primary" size="sm" :disabled="sending"
        data-testid="live-qa-allow" @click="stage('allow')"
      >{{ allowLabel }}</Button>
      <Button
        variant="danger" size="sm" :disabled="sending"
        data-testid="live-qa-deny" @click="stage('deny')"
      >{{ denyLabel }}</Button>
    </div>

    <div v-if="staged" class="live-qa-confirm" data-testid="live-qa-decide-confirm">
      <div class="live-qa-confirm-hd">
        <i18n-t keypath="sessions.live_qa_decision.send_decision" scope="global">
          <template #label><b>{{ stagedLabel }}</b></template>
        </i18n-t>
      </div>
      <!-- No @enter: the send is irreversible, so only the explicit Confirm
           button may fire it while a reason is being typed. -->
      <LiveQaGrowInput
        v-model="reason"
        :placeholder="staged === 'deny'
          ? t('sessions.live_qa_decision.reason_deny_placeholder')
          : t('sessions.live_qa_decision.note_placeholder')"
        :aria-label="t('sessions.live_qa_decision.reason_aria')"
        :disabled="sending"
        testid="live-qa-decide-reason"
      />
      <div class="live-qa-confirm-actions">
        <Button
          variant="ghost" size="sm" :disabled="sending"
          data-testid="live-qa-decide-cancel" @click="reset"
        >{{ t('common.actions.cancel') }}</Button>
        <Button
          variant="primary" size="sm" :disabled="sending"
          data-testid="live-qa-decide-send" @click="confirm"
        >{{ t('sessions.live_qa_answer.confirm_send') }}</Button>
      </div>
    </div>

    <p class="live-qa-answer-meta" :class="{ 'live-qa-failed': phase === 'failed' }">
      <template v-if="phase === 'sending'">{{ t('sessions.live_qa_decision.sending') }}</template>
      <template v-else-if="phase === 'failed'">✗ {{ detail }}</template>
      <template v-else-if="staged">{{ t('sessions.live_qa_decision.hint_staged') }}</template>
      <template v-else-if="isPlan">{{ t('sessions.live_qa_decision.hint_plan') }}</template>
      <template v-else>{{ t('sessions.live_qa_decision.hint_blocked') }}</template>
    </p>
  </div>

  <div v-else data-testid="live-qa-decision">
    <p v-if="menuState === 'loading'" class="live-qa-answer-meta"
       data-testid="live-qa-decide-loading">
      {{ t('sessions.live_qa_decision.reading_menu') }}
    </p>

    <p v-else-if="menuState === 'unavailable'" class="live-qa-answer-meta live-qa-failed"
       data-testid="live-qa-decide-unavailable">
      {{ menuDetail
        ? t('sessions.live_qa_decision.unavailable_detail', { detail: menuDetail })
        : t('sessions.live_qa_decision.unavailable') }}
    </p>

    <template v-else>
      <!-- A raw <button>, not <Button>, matching LiveQaAnswer.vue's
           `live-qa-pick` option row exactly: full-width icon+label content
           the Button primitive's slot doesn't fit. Reset chrome, pointer,
           and :focus-visible all live on `button.live-qa-pick` in
           assets/style.css (~line 2733), applied globally, not per-file. -->
      <button
        v-for="(label, oi) in pickOptions" :key="oi" type="button"
        class="live-qa-opt live-qa-pick" :class="{ 'live-qa-staged': pickStaged === oi }"
        :disabled="sending || undefined"
        data-testid="live-qa-decide-pick" @click="stagePick(oi)"
      >
        <span class="live-qa-optmark">{{ pickStaged === oi ? '✓' : '›' }}</span>
        <span class="live-qa-optbody"><span class="live-qa-optlbl">{{ label }}</span></span>
      </button>

      <div v-if="pickStaged !== null" class="live-qa-confirm"
           data-testid="live-qa-decide-confirm">
        <div class="live-qa-confirm-hd">
          <i18n-t keypath="sessions.live_qa_decision.send_pick" scope="global">
            <template #label><b>{{ pickOptions[pickStaged] }}</b></template>
          </i18n-t>
        </div>
        <div class="live-qa-confirm-actions">
          <Button
            variant="ghost" size="sm" :disabled="sending"
            data-testid="live-qa-decide-cancel" @click="resetPick"
          >{{ t('common.actions.cancel') }}</Button>
          <Button
            variant="primary" size="sm" :disabled="sending"
            data-testid="live-qa-decide-send" @click="confirmPick"
          >{{ t('sessions.live_qa_answer.confirm_send') }}</Button>
        </div>
      </div>

      <p class="live-qa-answer-meta" :class="{ 'live-qa-failed': phase === 'failed' }">
        <template v-if="phase === 'sending'">{{ t('sessions.live_qa_decision.sending') }}</template>
        <template v-else-if="phase === 'failed'">✗ {{ detail }}</template>
        <template v-else-if="pickStaged !== null">{{ t('sessions.live_qa_decision.hint_staged') }}</template>
        <template v-else>{{ t('sessions.live_qa_decision.hint_blocked') }}</template>
      </p>
    </template>
  </div>
</template>

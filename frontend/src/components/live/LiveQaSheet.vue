<script setup>
// Full Q&A sheet body for an ask-user-question / permission span in the
// /live card — the tap-through detail behind LiveTailRow's qa mini row and
// the NOW zone's "options ▾". Ported from the desktop AskUserQuestionCard:
// per question a header + all options as ○/✓ with descriptions, the chosen
// option tinted, a free-typed answer as ✎, the denial reason as an amber
// block.
//
// "Ask" is a property of the span's `kind`, not its name — an SDK-owned
// session parks its AskUserQuestion as a `permission.request` and the merge
// retires the `tool.AskUserQuestion` twin, so both shapes land here.
//
// When the span is a PENDING ask over a reachable bridge, the sheet delegates
// to the interactive operator surface: LiveQaAnswer for one question (pick ·
// note · type-your-own · chat), or LiveQaAnswerMulti for several (a Prev/Next
// stepper that collects every answer and delivers them in order on Send-all).
// A multi-select question stages as checkboxes and delivers a LIST of indices,
// which the bridge toggles row by row (`delivery._toggle_multi`) and the SDK
// tier comma-joins. Only an unreachable or completed span stays read-only.
//
// A PENDING permission request delegates to LiveQaDecision instead — the plan
// (`ExitPlanMode`) and gated-tool approval cards. A regin-owned session
// (`sdkOwned`) resolves it over `can_use_tool`'s typed channel, gated on the
// SDK-only `kind` attribute. A tmux-observed session has no typed channel —
// deciding means driving whatever widget is on screen with keystrokes — but
// is still decidable BY POSITION: from the request's own hook-captured
// `options` (real suggestions — Bash, Edit, and friends carry these) or, for
// a request with none (`ExitPlanMode` today), a fresh live-parsed read of the
// actual pane text (see `lib/agent_bridge/menu_parse.py`). Only a request with
// neither a decidable `kind` nor any real options at all — and one that isn't
// pending / reachable — stays the plain read-only status line.
import { computed, ref, watchEffect } from 'vue'
import { useI18n } from 'vue-i18n'
import LiveQaAnswer from './LiveQaAnswer.vue'
import LiveQaAnswerMulti from './LiveQaAnswerMulti.vue'
import LiveQaDecision from './LiveQaDecision.vue'
import LiveQaDismiss from './LiveQaDismiss.vue'
import MarkdownContent from '../MarkdownContent.vue'
import SessionInlineRequest from '../trace/SessionInlineRequest.vue'
import { requestsForTrace } from '../../composables/useNotificationCenter'
import {
  askOptLabel, askOptDescription, askIsChosen, askFreeText, askNote,
  askModeLabel, askModeMark, askOptMark,
  toolDisplayName,
} from '../../utils/traceFormatters.js'
import { isAskSpan } from '../../utils/liveRows.js'

const props = defineProps({
  span: { type: Object, required: true },
  sessionId: { type: String, default: '' },
  bridgeReachable: { type: Boolean, default: false },
  sdkOwned: { type: Boolean, default: false },
})
defineEmits(['answered'])
const { t } = useI18n()

const a = computed(() => props.span?.attributes || {})
// Not the span name: a parked ask arrives as a `permission.request` whose
// `kind` is `question` (liveRows.isAskSpan) — allow/deny means nothing to it,
// and the backend refuses a decision aimed at a question park.
const isAsk = computed(() => isAskSpan(props.span))
const pending = computed(() => props.span?.status_code === 'PENDING')
// Same rule as liveRows.permRowModel: the backend never writes decision
// fields onto permission spans — the denial IS the permission.denied span.
const permDenied = computed(() => props.span?.name === 'permission.denied'
  || a.value.decision === 'denied' || !!a.value.denied)
const permRequested = computed(() => (a.value.command_preview
  ? `$ ${a.value.command_preview}`
  : (a.value.requested_permission || `tool.${toolDisplayName(a.value.tool_name || 'tool')}`)))

const questions = computed(() => a.value.questions || [])
const codexRequest = computed(() => pending.value && requestsForTrace(props.sessionId)
  .find(row => row.codex_input && row.span_id === a.value.tool_use_id))
// Answerable for any live ask (one OR many questions, single- or multi-select)
// over a reachable bridge; the walk collects all answers then delivers them in
// order, each guarded by a focused-question check on the backend.
const answerableNow = computed(() => isAsk.value && pending.value
  && props.bridgeReachable && !!props.sessionId && questions.value.length >= 1)
// Reachability LATCHES per span. `bridge_reachable` rides the 4s map poll and
// the server reports it false whenever the pane registry could not be *read*
// — `store.resolve_reachable_pane` swallows a locked-DB OperationalError —
// which is a fact about the query, not about the session. Flowing that blip
// into the v-if below unmounts the answerer mid-answer and silently discards
// every staged answer (worst on a multi-question ask, where a whole walk is
// lost). A bridge that is genuinely gone still refuses loudly: the send's own
// `detail` says so. Keyed on span_id so the next ask re-evaluates from scratch.
const latchedFor = ref('')
watchEffect(() => {
  if (answerableNow.value) latchedFor.value = props.span?.span_id || ''
})
const canAnswer = computed(() => isAsk.value && pending.value
  && !!props.sessionId && questions.value.length >= 1
  && !!latchedFor.value && latchedFor.value === (props.span?.span_id || ''))
const isMulti = computed(() => questions.value.length > 1)

const permKind = computed(() => a.value.kind || '')
const isPlan = computed(() => permKind.value === 'plan')
const planText = computed(() => a.value.plan || '')
const decidableBase = computed(() => !isAsk.value && pending.value
  && props.bridgeReachable && !!props.sessionId)
const canDecideSdk = computed(() => decidableBase.value && props.sdkOwned
  && (isPlan.value || permKind.value === 'tool'))
// Real per-option labels the request's own hook payload carried (Bash, Edit,
// and friends — see permission_events._apply_permission_info). `< 2` means
// none, which is what a bare `option_count<=1` synthetic-deny fallback looks
// like from here too — either way the tmux tier falls back to a live pane
// read instead of trusting it.
const tmuxOptions = computed(() => (Array.isArray(a.value.options)
  ? a.value.options : []))
const canDecideTmux = computed(() => decidableBase.value && !props.sdkOwned)
// A held call needs no pane: regin-permit's hold stream is the channel.
const heldCard = computed(() => !isAsk.value && pending.value && !!props.sessionId
  && !props.sdkOwned && !!a.value.mod_held && !!a.value.tool_use_id)
const canDecide = computed(() => canDecideSdk.value || canDecideTmux.value
  || heldCard.value)
const permEyebrow = computed(() => (isPlan.value
  ? t('sessions.live_qa_sheet.plan_eyebrow')
  : t('sessions.live_qa_sheet.requested', { tool: toolDisplayName(a.value.tool_name || 'tool') })))

function chosen(q, opt) {
  return !pending.value && askIsChosen(props.span, q, opt)
}
</script>

<template>
  <div v-if="isAsk" data-testid="live-qa-sheet">
    <SessionInlineRequest
      v-if="codexRequest"
      :key="codexRequest.span_id"
      :row="codexRequest"
      @answered="$emit('answered')"
    />
    <LiveQaAnswerMulti
      v-else-if="canAnswer && isMulti"
      :span="span"
      :session-id="sessionId"
      @answered="$emit('answered')"
    />
    <LiveQaAnswer
      v-else-if="canAnswer"
      :span="span"
      :session-id="sessionId"
      @answered="$emit('answered')"
    />
    <template v-else>
      <p v-if="pending" class="live-qa-pending-note">
        {{ t('sessions.live_qa_sheet.readonly_note') }}
      </p>
      <p v-if="!questions.length" class="live-qa-pending-note">
        {{ t('sessions.live_qa_sheet.loading_question') }}
      </p>
      <div v-for="(q, qi) in questions" :key="qi" class="live-qa-card">
        <div class="live-qa-card-hd">
          <div v-if="q.header" class="live-qa-h">{{ q.header }}</div>
          <div class="live-qa-title">{{ q.question }}</div>
          <div class="live-qa-mode" :class="{ 'live-qa-mode-multi': q.multiSelect }">
            <span aria-hidden="true">{{ askModeMark(q.multiSelect) }}</span>
            {{ askModeLabel(q.multiSelect) }}
          </div>
        </div>
        <div
          v-for="(opt, oi) in (q.options || [])"
          :key="oi"
          class="live-qa-opt"
          :class="{ 'live-qa-chosen': chosen(q, opt) }"
        >
          <span class="live-qa-optmark">{{ askOptMark(q.multiSelect, chosen(q, opt)) }}</span>
          <span class="live-qa-optbody">
            <span class="live-qa-optlbl">{{ askOptLabel(opt) }}</span>
            <span v-if="askOptDescription(opt)" class="live-qa-optdesc">
              {{ askOptDescription(opt) }}
            </span>
            <details v-if="opt && opt.preview" class="live-qa-preview" @click.stop>
              <summary>{{ t('sessions.live_qa_answer.preview') }}</summary>
              <pre>{{ opt.preview }}</pre>
            </details>
          </span>
        </div>
        <div v-if="askFreeText(span, q)" class="live-qa-opt live-qa-free">
          <span class="live-qa-optmark">✎</span>
          <span class="live-qa-optbody">
            <span class="live-qa-optlbl">{{ askFreeText(span, q) }}</span>
            <span class="live-qa-optdesc">{{ t('sessions.live_qa_sheet.typed_other') }}</span>
          </span>
        </div>
        <div v-if="askNote(span, q)" class="live-qa-note">{{ t('sessions.live_qa_sheet.note', { note: askNote(span, q) }) }}</div>
      </div>
    </template>

    <LiveQaDismiss
      v-if="canAnswer"
      :session-id="sessionId"
      @dismissed="$emit('answered')"
    />

    <div v-if="a.denied && a.denial_reason" class="live-qa-deny">
      <div class="live-qa-h">{{ t('sessions.live_qa_sheet.denied_injected') }}</div>
      {{ a.denial_reason }}
    </div>
  </div>

  <div v-else data-testid="live-qa-sheet">
    <div class="live-qa-card">
      <div class="live-qa-card-hd">
        <div class="live-qa-h">{{ permEyebrow }}</div>
        <div class="live-qa-title live-mono">{{ permRequested }}</div>
      </div>
      <div v-if="planText" class="live-qa-plan" data-testid="live-qa-plan">
        <MarkdownContent :markdown="planText" />
      </div>
      <div
        v-if="!canDecide"
        class="live-qa-opt"
        :class="pending ? '' : (permDenied ? 'live-qa-free' : 'live-qa-chosen')"
      >
        <span class="live-qa-optmark">{{ pending ? '…' : (permDenied ? '✗' : '✓') }}</span>
        <span class="live-qa-optbody">
          <span class="live-qa-optlbl">
            {{ pending ? t('sessions.live_qa_sheet.waiting_decision')
              : t(permDenied ? 'sessions.live_qa_sheet.denied' : 'sessions.live_qa_sheet.granted') }}
          </span>
          <span v-if="a.reason || a.denial_reason" class="live-qa-optdesc">
            {{ a.reason || a.denial_reason }}
          </span>
        </span>
      </div>
    </div>
    <LiveQaDecision
      v-if="canDecide"
      :session-id="sessionId"
      :kind="permKind"
      :tool-use-id="a.tool_use_id || ''"
      :sdk-owned="sdkOwned"
      :tmux-options="tmuxOptions"
      :tmux-live="canDecideTmux"
      :tmux-reachable="canDecideTmux"
      :held-card="heldCard"
      @decided="$emit('answered')"
    />
  </div>
</template>

<style scoped>
/* The plan is markdown, not a preview blob: rendered, scrolled inside the card
   rather than growing it, and wrapped — a 375px sheet must never scroll
   sideways. */
.live-qa-plan {
  padding: 8px 12px;
  max-height: 40dvh;
  overflow-y: auto;
  overflow-wrap: anywhere;
  font-size: 12.5px;
}
</style>

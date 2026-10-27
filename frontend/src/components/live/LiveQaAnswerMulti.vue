<script setup>
// Interactive answerer for a PENDING MULTI-question ask over a reachable bridge
// — the operator surface behind LiveQaSheet when an ask carries more than one
// question. A multi-select tab stages as checkboxes and delivers a LIST of
// indices; every other tab is one pick.
//
// The claude select TUI shows one question at a time and lets a human step
// forward AND back to revise, so this mirrors that: the operator picks an answer
// per question (Prev/Next to move, change any freely), and NOTHING reaches the
// pane until "Send all". Then the answers are delivered in order to the SAME
// proven single-question endpoint — submitting question i makes the pane render
// question i+1 — each POST carrying `confirm_text` (that question) so the
// backend refuses if a failed advance left an earlier question focused. Collect-
// then-send is what makes "go back and change an answer" safe: revision happens
// in the card, before anything irreversible reaches the live agent.
//
// Each question keeps ONE answer object holding BOTH verbs' state ({kind,
// index, label, note, text}): tapping an option after typing a custom answer
// only flips `kind`, so switching back to "Type your own" restores the text
// instead of silently discarding it — a wiped draft here once delivered the
// wrong option to a live agent. The pre-send summary shows exactly what
// `payloadFor` will deliver per question, so the operator confirms what they
// see, not what they remember.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import LiveQaGrowInput from './LiveQaGrowInput.vue'
import {
  askOptLabel, askOptDescription, askModeLabel, askModeMark, askOptMark,
} from '../../utils/traceFormatters.js'

const props = defineProps({
  span: { type: Object, required: true },
  sessionId: { type: String, required: true },
})
const emit = defineEmits(['answered'])
const { t } = useI18n()

const questions = computed(() => props.span?.attributes?.questions || [])
const total = computed(() => questions.value.length)
const idx = ref(0)
const q = computed(() => questions.value[idx.value] || null)
const options = computed(() => q.value?.options || [])

function blankAnswer() {
  return { kind: null, index: -1, label: '', note: '', text: '', indices: [] }
}
// answers[i].kind: null (unanswered) | 'option' | 'multi' | 'free'
const answers = ref(questions.value.map(() => blankAnswer()))
function answerAt(i) {
  if (!answers.value[i]) answers.value[i] = blankAnswer()
  return answers.value[i]
}
const cur = computed(() => answers.value[idx.value] || null)

const phase = ref('ready') // ready | sending | failed
const detail = ref('')
const sendingCount = ref(0)
const sending = computed(() => phase.value === 'sending')

const multiSelect = computed(() => !!q.value?.multiSelect)

function pickOption(oi) {
  if (sending.value) return
  const a = answerAt(idx.value)
  // A multi-select tab accumulates instead of replacing: tapping toggles the
  // index in place, mirroring the terminal's checkboxes. Emptying the set
  // returns the tab to unanswered, so Send-all still blocks on it.
  if (multiSelect.value) {
    const chosen = new Set(a.indices || [])
    if (chosen.has(oi)) chosen.delete(oi)
    else chosen.add(oi)
    a.indices = [...chosen].sort((x, y) => x - y)
    a.kind = a.indices.length ? 'multi' : null
    return
  }
  // A note is written against one specific option — changing the pick must
  // not carry it over (the typed free-text draft, by contrast, is kept).
  if (a.index !== oi) a.note = ''
  a.kind = 'option'
  a.index = oi
  a.label = askOptLabel(options.value[oi])
}
function isPicked(i, oi) {
  const a = answers.value[i]
  if (!a) return false
  if (a.kind === 'multi') return (a.indices || []).includes(oi)
  return a.kind === 'option' && a.index === oi
}
function startFree() {
  if (sending.value) return
  answerAt(idx.value).kind = 'free'
}

function answered(a) {
  if (!a) return false
  if (a.kind === 'option') return true
  if (a.kind === 'multi') return (a.indices || []).length > 0
  return a.kind === 'free' && !!(a.text || '').trim()
}
const curAnswered = computed(() => answered(cur.value))
const allAnswered = computed(() => total.value > 0
  && questions.value.every((_, i) => answered(answers.value[i])))

function go(delta) {
  if (sending.value) return
  const n = idx.value + delta
  if (n >= 0 && n < total.value) idx.value = n
}
function jumpTo(i) {
  if (!sending.value && i >= 0 && i < total.value) idx.value = i
}
function onFieldEnter() {
  if (idx.value < total.value - 1 && curAnswered.value) go(1)
}

// Mirror LiveQaAnswer's single-question mapping, per question: a plain pick
// sends its option index; a note (the TUI has no note field) rides the "Type
// something." entry as `label — note`; a free answer types at that same index.
function payloadFor(i) {
  const a = answers.value[i]
  const qq = questions.value[i]
  const confirm_text = qq?.question || undefined
  const freeIndex = (qq?.options || []).length
  if (a.kind === 'free') return { option_index: freeIndex, text: a.text.trim(), confirm_text }
  if (a.kind === 'multi') {
    const labels = a.indices.map(i => askOptLabel((qq?.options || [])[i]))
    return {
      option_index: [...a.indices],
      option_count: (qq?.options || []).length,
      label: labels.filter(Boolean).join(', '),
      confirm_text,
    }
  }
  const note = (a.note || '').trim()
  if (note) return { option_index: freeIndex, text: `${a.label} — ${note}`, label: a.label, confirm_text }
  return { option_index: a.index, label: a.label, confirm_text }
}

// The exact text each question will deliver, read off the payload itself so
// the summary structurally cannot drift from the POST.
function summaryText(i) {
  if (!answers.value[i] || !answers.value[i].kind) return ''
  const p = payloadFor(i)
  return p.text || p.label || ''
}

// One atomic POST: the backend walks every tab and presses Submit, verifying
// focus per question — so a dropped round-trip can never leave the ask half
// filled, and the operator's revisions all happened here before send.
async function sendAll() {
  if (!allAnswered.value || sending.value) return
  phase.value = 'sending'
  detail.value = ''
  sendingCount.value = total.value
  const payload = questions.value.map((_, i) => payloadFor(i))
  let res = null
  try {
    res = await api.post(`/sessions/${props.sessionId}/bridge-answer`, { answers: payload })
  } catch { res = null }
  if (res && res.delivered) {
    emit('answered')
  } else {
    phase.value = 'failed'
    detail.value = res?.detail || res?.msg || t('sessions.live_qa_answer.send_failed')
  }
}
</script>

<template>
  <div data-testid="live-qa-answer-multi">
    <div class="live-qa-card">
      <div class="live-qa-card-hd">
        <div class="live-qa-step" data-testid="live-qa-step">{{ t('sessions.live_qa_answer_multi.step', { n: idx + 1, total }) }}</div>
        <div v-if="q?.header" class="live-qa-h">{{ q.header }}</div>
        <div class="live-qa-title">{{ q?.question }}</div>
        <div class="live-qa-mode" :class="{ 'live-qa-mode-multi': multiSelect }">
          <span aria-hidden="true">{{ askModeMark(multiSelect) }}</span>
          {{ askModeLabel(multiSelect) }}
        </div>
      </div>
      <component
        :is="'button'"
        v-for="(opt, oi) in options"
        :key="oi"
        class="live-qa-opt live-qa-pick"
        :class="{ 'live-qa-staged': isPicked(idx, oi) }"
        :aria-pressed="multiSelect ? isPicked(idx, oi) : undefined"
        :disabled="sending || undefined"
        data-testid="live-qa-pick"
        @click="pickOption(oi)"
      >
        <span class="live-qa-optmark">{{ multiSelect ? askOptMark(true, isPicked(idx, oi)) : (isPicked(idx, oi) ? '◉' : '○') }}</span>
        <span class="live-qa-optbody">
          <span class="live-qa-optlbl">{{ askOptLabel(opt) }}</span>
          <span v-if="askOptDescription(opt)" class="live-qa-optdesc">{{ askOptDescription(opt) }}</span>
        </span>
      </component>
      <component
        :is="'button'"
        class="live-qa-opt live-qa-pick"
        :class="{ 'live-qa-staged': cur && cur.kind === 'free' }"
        :disabled="sending || undefined"
        data-testid="live-qa-stage-free"
        @click="startFree"
      >
        <span class="live-qa-optmark">✎</span>
        <span class="live-qa-optbody">
          <span class="live-qa-optlbl">{{ t('sessions.live_qa_answer_multi.type_own') }}</span>
          <span v-if="cur && cur.kind !== 'free' && (cur.text || '').trim()" class="live-qa-optdesc">
            {{ t('sessions.live_qa_answer_multi.draft_kept', { text: cur.text.trim() }) }}
          </span>
        </span>
      </component>
    </div>

    <LiveQaGrowInput
      v-if="cur && cur.kind === 'option'"
      v-model="cur.note"
      :placeholder="t('sessions.live_qa_answer.note_placeholder')"
      :aria-label="t('sessions.live_qa_answer.note_aria')"
      :disabled="sending"
      testid="live-qa-note-input"
      @enter="onFieldEnter"
    />
    <LiveQaGrowInput
      v-else-if="cur && cur.kind === 'free'"
      v-model="cur.text"
      :placeholder="t('sessions.live_qa_answer.free_placeholder')"
      :aria-label="t('sessions.live_qa_answer.type_own_answer')"
      :disabled="sending"
      testid="live-qa-free-input"
      @enter="onFieldEnter"
    />

    <div v-if="allAnswered" class="live-qa-summary" data-testid="live-qa-summary">
      <div class="live-qa-summary-hd">{{ t('sessions.live_qa_answer_multi.summary_hd') }}</div>
      <component
        :is="'button'"
        v-for="(qq, i) in questions"
        :key="i"
        class="live-qa-summary-row"
        :class="{ 'live-qa-summary-cur': i === idx }"
        :disabled="sending || undefined"
        data-testid="live-qa-summary-row"
        @click="jumpTo(i)"
      >
        <span class="live-qa-summary-mark">{{ answers[i] && answers[i].kind === 'free' ? '✎' : '›' }}</span>
        <span class="live-qa-summary-txt">{{ summaryText(i) }}</span>
      </component>
    </div>

    <div class="live-qa-nav">
      <Button
        variant="ghost" size="sm" :disabled="sending || idx === 0"
        data-testid="live-qa-prev" @click="go(-1)"
      >{{ t('sessions.live_qa_answer_multi.prev') }}</Button>
      <Button
        v-if="idx < total - 1"
        variant="ghost" size="sm" :disabled="sending || !curAnswered"
        data-testid="live-qa-next" @click="go(1)"
      >{{ t('sessions.live_qa_answer_multi.next') }}</Button>
      <Button
        variant="primary" size="sm" class="live-qa-send" :disabled="sending || !allAnswered"
        data-testid="live-qa-send-all" @click="sendAll"
      >{{ t('sessions.live_qa_answer_multi.send_all') }}</Button>
    </div>

    <p class="live-qa-answer-meta" :class="{ 'live-qa-failed': phase === 'failed' }">
      <template v-if="phase === 'sending'">{{ t('sessions.live_qa_answer_multi.sending', { n: sendingCount }) }}</template>
      <template v-else-if="phase === 'failed'">
        {{ t('sessions.live_qa_answer_multi.failed_hint', { detail }) }}
      </template>
      <template v-else-if="allAnswered">{{ t('sessions.live_qa_answer_multi.hint_review') }}</template>
      <template v-else>{{ t('sessions.live_qa_answer_multi.hint_answer') }}</template>
    </p>
  </div>
</template>

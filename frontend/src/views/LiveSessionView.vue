<script setup>
// /live/:id? — mobile session-tail card. One card, four zones: header,
// fold row, tail (the ONLY scroll region), sticky NOW zone; row detail /
// full-message / filter interactions live in bottom sheets. Data + poll
// lifecycle live in useLiveTail; row semantics in utils/liveRows.js.
import { ref, computed, watch, nextTick, onMounted, onUnmounted, provide } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { endedReasonLabel } from '../utils/endedReason.js'
import api from '../api'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import Input from '../components/ui/Input.vue'
import Checkbox from '../components/ui/Checkbox.vue'
import MarkdownContent from '../components/MarkdownContent.vue'
import LiveTailRow from '../components/live/LiveTailRow.vue'
import LiveNowZone from '../components/live/LiveNowZone.vue'
import LiveQueuedChips from '../components/live/LiveQueuedChips.vue'
import LiveSheet from '../components/live/LiveSheet.vue'
import LiveSessionPicker from '../components/live/LiveSessionPicker.vue'
import LiveLaunchSheet from '../components/live/LiveLaunchSheet.vue'
import { terminalLaunchRoute } from '../utils/launchTarget.js'
import LiveQaSheet from '../components/live/LiveQaSheet.vue'
import LiveAgentSheet from '../components/live/LiveAgentSheet.vue'
import LiveAgentDetail from '../components/live/LiveAgentDetail.vue'
import LiveTaskSheet from '../components/live/LiveTaskSheet.vue'
import LiveTerminalSheet from '../components/live/LiveTerminalSheet.vue'
import LiveCtxMeter from '../components/live/LiveCtxMeter.vue'
import LiveScopeBar from '../components/live/LiveScopeBar.vue'
import SessionConfigPanel from '../components/trace/SessionConfigPanel.vue'
import { TURN_OPTION_FIELDS } from '../utils/launchVocabulary.js'
import { useLiveTail } from '../composables/useLiveTail.js'
import { useLiveAgents } from '../composables/useLiveAgents.js'
import { useLiveScope } from '../composables/useLiveScope.js'
import { useQueuedPrompts } from '../composables/useQueuedPrompts.js'
import { useSuccessorFollow } from '../composables/useSuccessorFollow'
import { DURATION, fmtDuration } from '../utils/time.js'
import { fmtClock, fmtModel, terminalSpanLabel } from '../utils/traceFormatters.js'
import { phaseLabel } from '../utils/sessionStatus.js'
import { parseLocalIso } from '../utils/sessionActivity.js'
import {
  CATEGORIES, filterSpans, countByCategory, isSignal, rowKind, isQaSpan,
  isAskSpan, activityCopyPayload, taskSummaryOf,
} from '../utils/liveRows.js'
import { categoryOf } from '../utils/traceFormatters.js'

const i18n = useI18n()
const { t, n } = i18n
const route = useRoute()
const router = useRouter()
const {
  sessionId, meta, spans, hasMoreOlder, earlierCount,
  loading, loadingOlder, error, ended, active, stale,
  connectionLost, appendedSpans, degradedRootIds,
  start, stop, loadOlder, mergeSpans,
} = useLiveTail(() => route.params.id)

// The server phase is the single state truth. The header always shows the
// MAIN agent (agent_phase.main); the NOW zone gets the scoped agent's phase
// when scoped, else main (computed inline in the template). Empty until the
// first summary lands.
const mainPhase = computed(() => meta.value.agent_phase?.main || meta.value.phase || '')

// Queued / steer prompts (server-authoritative), plus the edit/remove round
// trips for the rows that carry a server id.
const queued = useQueuedPrompts(
  () => meta.value.queued_prompts, () => sessionId.value)

async function onQueueEdit({ id, text, done }) {
  if (await queued.edit(id, text)) done?.()
}

// Agent roster: the server's whole-session agent_roster is the single
// source of truth (window-independent — the loaded tail silently drops
// agents whose markers aged out); the server owns classification.
const liveAgents = useLiveAgents(() => spans.value, () => meta.value.agent_roster)
// Per-agent span scoping: scopeId swaps the tail for one subagent's own
// trace; the header keeps showing MAIN-session truth. Scroll save/restore on
// enter/exit stays here (this view owns the tail element) via a watch.
const scope = useLiveScope(() => spans.value, () => liveAgents.agents)

// ── Filters (signal tier + category + search, all in the filter sheet) ──
const showSystem = ref(false)
const filterCat = ref('all')
const filterQuery = ref('')
const filtersActive = computed(() =>
  showSystem.value || filterCat.value !== 'all' || !!filterQuery.value.trim())

// Chip counts must equal selectable rows: count over the list the rows
// actually use — same signal/system tier AND the live search query (a chip
// advertising 12 rows must not select down to an empty tail because a
// query was active). One shared tier+query pass; the category chip is a
// cheap refinement of it.
// Scope partition first: main scope drops agent-internal spans, an
// agent scope keeps only that agent's — then the usual signal/query lens.
const searchedSpans = computed(() => filterSpans(scope.scopedSpans, {
  showSystem: showSystem.value,
  category: 'all',
  query: filterQuery.value,
}))
const visibleRows = computed(() => (filterCat.value === 'all'
  ? searchedSpans.value
  : searchedSpans.value.filter(s => categoryOf(s) === filterCat.value)))
const counts = computed(() => countByCategory(searchedSpans.value))
// System-span count for the toggle label — independent of the toggle state.
const hiddenSystemCount = computed(() =>
  spans.value.filter(s => !isSignal(s)).length)

// subagent.start parents → indented child rows (same cue as the Terminal log)
const subagentIds = computed(() => {
  const ids = new Set()
  for (const s of spans.value) if (s.name === 'subagent.start') ids.add(s.span_id)
  return ids
})

// Blinking caret rides the newest visible row while the session runs —
// suppressed unless the MAIN agent is actively working/blocked (idle,
// inactive-stale, ended never blink).
const CARET_LIVE_PHASES = new Set(['working', 'waiting-permission', 'waiting-input'])
const caretSpanId = computed(() => {
  // Scoped: the caret is a MAIN-session liveness cue — suppress it in an
  // agent scope (a finished agent's frozen tail must not blink).
  if (ended.value || scope.scopeId || !CARET_LIVE_PHASES.has(mainPhase.value)) return null
  // Phase bands are structure, not content — the caret belongs on the
  // newest real row even when a band is last.
  const rows = visibleRows.value
  for (let i = rows.length - 1; i >= 0; i--) {
    if (rowKind(rows[i]) !== 'phase') return rows[i].span_id
  }
  return null
})

// ── Header ──
const goalOpen = ref(false)
const hdScrolled = ref(false)
// Header status = the MAIN agent's server phase: { class, label }. The dot
// pulses only while working; waiting-* gets amber attention; idle a steady
// green; inactive-stale amber; ended a grey done dot. A pre-summary fallback
// keeps the header honest for the sub-second before the first phase lands.
//
// This header renders a FINER grain than the six-state fold in
// sessionStatus.js — it keeps `idle` (alive at the prompt) apart from
// `working`, and `stopping` apart from both, because an operator staring at
// one session wants the distinction a rail dot has no room for. The words
// still come from that vocabulary, so nothing here is a synonym for a state
// the sessions list or the ⌘J palette already named.
// Labels are resolved inside headerStatus, not here, so a locale switch
// re-renders them.
const PHASE_STATUS = {
  ended: { cls: 'live-status-ended', label: () => `✓ ${phaseLabel('ended')}` },
  'inactive-stale': { cls: 'live-status-stale', label: () => phaseLabel('inactive-stale') },
  idle: { cls: 'live-status-idle', label: () => phaseLabel('idle') },
  'waiting-permission': { cls: 'live-status-waiting', label: () => phaseLabel('waiting-permission') },
  'waiting-input': { cls: 'live-status-waiting', label: () => phaseLabel('waiting-input') },
  working: { cls: 'live-status-running', label: () => phaseLabel('working') },
  // Amber and pulsing: the turn is open, so `working` is what the header
  // would otherwise say for a session that is in fact stalled on the network.
  retrying: { cls: 'live-status-retrying', label: () => phaseLabel('retrying') },
  // Only a run regin owns reaches these: the server reads them off the live
  // runner, which knows things no span-derived heuristic can see.
  starting: { cls: 'live-status-running', label: () => phaseLabel('starting') },
  stopping: { cls: 'live-status-waiting', label: () => phaseLabel('stopping') },
}
function phaseStatusEntry() {
  const s = PHASE_STATUS[mainPhase.value]
  if (s) return s
  if (ended.value) return PHASE_STATUS.ended
  if (stale.value) return PHASE_STATUS['inactive-stale']
  return PHASE_STATUS.working
}
const headerStatus = computed(() => {
  const s = phaseStatusEntry()
  return { cls: s.cls, label: s.label() }
})
// "14m", "1h05m": the header's whole-minute session length.
const SESSION_LENGTH = { ...DURATION.coarse, sep: '', pad: true, round: true }
const runLengthLabel = computed(() => {
  const t0 = parseLocalIso(meta.value.started_at)?.getTime() ?? NaN
  const t1 = parseLocalIso(meta.value.last_seen)?.getTime() ?? NaN
  if (!Number.isFinite(t0) || !Number.isFinite(t1)) return ''
  return `${fmtDuration(Math.max(0, t1 - t0), SESSION_LENGTH)} · ${fmtClock(meta.value.last_seen)}`
})

// ── Header tasks chip + agents button ──
// Tasks: done/total sourced ONLY from the server's final snapshot (loaded
// tail spans fold away and would make a client tally diverge).
const taskSummary = computed(() => taskSummaryOf(meta.value.task_list?.final))

// Header meta line: repo · model + the segment-aware live-peak ctx%.
const ctxPct = computed(() => {
  const p = meta.value.context_pct
  return typeof p === 'number' ? p : null
})
const metaIdLabel = computed(() => [
  meta.value.repo,
  meta.value.model ? fmtModel(meta.value.model) : '',
].filter(Boolean).join(' · '))

// ── Tail scroll: follow-tail when pinned, "N new" chip when scrolled up ──
const tailEl = ref(null)
const cardEl = ref(null)
const nowZoneRef = ref(null)
const newCount = ref(0)
const enteringIds = ref(new Set())

function isPinned() {
  const el = tailEl.value
  return !el || el.scrollHeight - el.scrollTop - el.clientHeight < 40
}

function scrollToBottom(smooth) {
  const el = tailEl.value
  if (el) el.scrollTo({ top: el.scrollHeight, behavior: smooth ? 'smooth' : 'auto' })
}

// Entering a scope pins the (short) scoped tail to its bottom; exiting
// restores the main tail's exact pre-scope scroll position.
let scopeReturnScroll = 0
watch(() => scope.scopeId, (id, prev) => {
  if (id && !prev) scopeReturnScroll = tailEl.value?.scrollTop ?? 0
  nextTick(() => {
    if (id) scrollToBottom(false)
    else if (tailEl.value) tailEl.value.scrollTop = scopeReturnScroll
  })
})

// Pinned-ness as of the last user scroll. The NOW zone's ResizeObserver
// cannot measure isPinned() AFTER a height change (a grown footer shrinks
// the tail and misreads a pinned user as scrolled up), so the pre-change
// answer is tracked here and consumed by onNowZoneResize.
let pinnedBeforeResize = true
let nowRo = null

function onTailScroll() {
  const el = tailEl.value
  if (!el) return
  hdScrolled.value = el.scrollTop > 4
  pinnedBeforeResize = isPinned()
  if (newCount.value && isPinned()) newCount.value = 0
}

// NOW-zone height changes (composer mount/unmount, textarea autogrow):
// keep the "N new" chip riding the zone (--live-now-h) and re-pin the tail
// if the user was pinned before the change.
function onNowZoneResize(el) {
  cardEl.value?.style.setProperty('--live-now-h', `${el.offsetHeight}px`)
  if (pinnedBeforeResize) nextTick(() => scrollToBottom(false))
}

// Outstanding entrance-animation timers, cleared on unmount so a late poll's
// 600ms callback can't fire against a torn-down view.
const enterTimers = new Set()
function markEntering(rows) {
  if (!rows.length) return
  const next = new Set(enteringIds.value)
  for (const s of rows) next.add(s.span_id)
  enteringIds.value = next
  const t = setTimeout(() => {
    enterTimers.delete(t)
    const cleared = new Set(enteringIds.value)
    for (const s of rows) cleared.delete(s.span_id)
    enteringIds.value = cleared
  }, 600)
  enterTimers.add(t)
}

// Poll appends drive follow-tail + the chip; the chip counts only spans the
// user would SEE under the current filter (spec 8c).
watch(appendedSpans, async (added) => {
  const pinned = isPinned()
  const visNew = filterSpans(added, {
    showSystem: showSystem.value,
    category: filterCat.value,
    query: filterQuery.value,
  })
  if (!visNew.length) return
  markEntering(visNew)
  if (pinned) {
    await nextTick()
    scrollToBottom(true)
  } else {
    newCount.value += visNew.length
  }
})

function jumpToNew() {
  // Instant, not smooth: rows keep arriving on a live session, and a
  // mid-animation arrival reads the tail as unpinned — re-incrementing the
  // chip that was just cleared and landing short of the bottom.
  scrollToBottom(false)
  newCount.value = 0
}

// ── Fold: unfold one older page, viewport anchored across the prepend ──
async function unfold() {
  const el = tailEl.value
  const prevH = el ? el.scrollHeight : 0
  const prevTop = el ? el.scrollTop : 0
  await loadOlder()
  await nextTick()
  if (el) el.scrollTop = el.scrollHeight - prevH + prevTop
}

// ── Bottom sheets (message / detail / filter) ──
const sheet = ref(null) // { kind: 'message'|'detail'|'filter'|'agent', spanId?, agentId? }
let savedTailScroll = 0
const sheetOpen = computed({
  get: () => !!sheet.value,
  set(v) { if (!v) closeSheet() },
})
const sheetKind = computed(() => sheet.value?.kind)
// Resolved live so a lazy content fetch re-renders the open sheet. The
// scoped tail's synthesized rows (leading prompt / trailing result) exist
// only in scope.scopedSpans, so fall through to it — else their sheet would
// resolve to nothing and be instantly closed by the pruned-span watcher.
const sheetSpan = computed(() => {
  const id = sheet.value?.spanId
  if (!id) return null
  return spans.value.find(s => s.span_id === id)
    || scope.scopedSpans.find(s => s.span_id === id)
    || null
})
const codexConversation = computed(() => meta.value?.agent_kind === 'codex')
provide('codexConversation', codexConversation)

// A span-pinned sheet whose span gets pruned mid-open (placeholder resolved,
// window aged out) would linger as a blank title bar over an empty body —
// close it instead of stranding it.
watch(sheetSpan, (s) => {
  if (sheet.value?.spanId && !s) closeSheet()
})

// `payload` doubles as a span (message/detail/qa) or a roster agent entry
// (agent kind, keyed by agentId) — one function for both keeps the sheet's
// surface area from growing per kind. The agent sheet re-resolves its entry
// live off the roster (sheetTitle/sheetCopy/template), so a status change
// while open still reflects — unlike a span, an agentId never ages out.
function openSheet(kind, payload) {
  savedTailScroll = tailEl.value ? tailEl.value.scrollTop : 0
  sheet.value = { kind, spanId: payload?.span_id, agentId: payload?.agentId }
}

function closeSheet() {
  sheet.value = null
  nextTick(() => {
    if (tailEl.value) tailEl.value.scrollTop = savedTailScroll
  })
}

// A rename of the session in view, pending until the router applies it. An
// operator navigating in that window has decided where they are going, so
// their push must not be undone by a replace that was already on its way —
// every user-initiated navigation retracts it (`goTo`).
let canonicalizedTo = null

function goTo(traceId) {
  canonicalizedTo = null
  router.push('/live/' + traceId)
}

function onPickSession(row) {
  closeSheet()
  if (row.trace_id && row.trace_id !== sessionId.value) goTo(row.trace_id)
}

// A launched run exists before it has done anything, so navigate straight to
// its trace: the sheet's job ends at "it started", and everything after that —
// including the questions it parks — is the card's normal live path.
//
// A *resumed* run continues the session already in view, so stay on it and
// re-init: the route does not change and the watcher below never fires, which
// would leave the card showing the ended tail it had before the run restarted.
// `sameSession` rather than an id comparison because a merged run answers to
// two ids — the card is usually open on the child's while the run relaunches
// under its own — and both render the same trace.
function onLaunched(launched) {
  const { traceId, sameSession } = launched
  closeSheet()
  if (!traceId) return
  const terminal = terminalLaunchRoute(launched)
  if (terminal) router.push(terminal)
  else if (sameSession || traceId === route.params.id) init()
  else goTo(traceId)
}

// Sheet title/copy are dispatch tables keyed on kind (not if-ladders): the
// static-title kinds collapse to one lookup, leaving only the span-derived
// kinds to compute.
const sheetTitle = computed(() => {
  const fixed = {
    filter: 'sessions.live_session_view.sheet_title.filter',
    sessions: 'sessions.live_session_view.sheet_title.sessions',
    launch: 'sessions.live_session_view.sheet_title.launch',
    config: 'sessions.session_config.title',
    agents: 'sessions.live_session_view.sheet_title.agents',
    tasks: 'sessions.live_session_view.sheet_title.tasks',
    terminal: 'sessions.live_session_view.sheet_title.terminal',
  }[sheetKind.value]
  if (fixed) return t(fixed)
  if (sheetKind.value === 'agent') {
    const ag = liveAgents.agents.find(a => a.agentId === sheet.value?.agentId)
    return ag
      ? `${ag.agentType}${ag.startClock ? ' · ' + ag.startClock : ''}`
      : t('sessions.live_session_view.sheet_title.agent')
  }
  const s = sheetSpan.value
  if (!s) return ''
  if (sheetKind.value === 'qa') {
    const ask = isAskSpan(s)
    if (ask && s.status_code === 'PENDING') return t('sessions.live_session_view.sheet_title.ask_waiting')
    return t(ask
      ? 'sessions.live_session_view.sheet_title.ask_at'
      : 'sessions.live_session_view.sheet_title.permission_at', { clock: fmtClock(s.start_time) })
  }
  const who = s.name === 'prompt' ? t('sessions.live_tail_row.you') : t('sessions.live_tail_row.assistant')
  const label = sheetKind.value === 'message' ? who : terminalSpanLabel(s)
  return `${label} · ${fmtClock(s.start_time)}`
})

const sheetCopy = computed(() => {
  const s = sheetSpan.value
  const a = s?.attributes || {}
  // null, not '' — an empty string still renders the Copy button and flips
  // it to a misleading "✓ Copied" for nothing.
  const byKind = {
    message: () => s?.attributes?.text || '',
    detail: () => (s ? activityCopyPayload(s) : null),
    qa: () => (isAskSpan(s)
      ? JSON.stringify({ questions: a.questions || [], answers: a.answers || null }, null, 2)
      : (a.command_preview || a.requested_permission || null)),
    agent: () => (liveAgents.agents.find(x => x.agentId === sheet.value?.agentId)
      ?.promptPreview || null),
  }[sheetKind.value]
  return byKind ? byKind() : null
})

const detailAttrs = computed(() => {
  const a = sheetSpan.value?.attributes || {}
  return Object.entries(a).map(([k, v]) =>
    [k, typeof v === 'string' ? v : JSON.stringify(v)])
})

// Message tap → full text sheet; ask/permission tap → Q&A sheet; activity
// tap → attrs sheet, lazy-fetching full attributes for shallow rows
// (mirrors the Terminal's onRowClick).
function onRowSelect(span) {
  if (rowKind(span) === 'msg' && span.attributes?.text) {
    openSheet('message', span)
    return
  }
  if (isQaSpan(span)) {
    openSheet('qa', span)
    // Only ask spans lazy-load: a shallow ask lacks `questions`; an allow/deny
    // permission span never carries them, so this guard would refetch on every
    // tap.
    if (isAskSpan(span)
      && !(span.attributes?.questions || []).length) fetchContent(span)
    return
  }
  openSheet('detail', span)
  if (!Object.keys(span.attributes || {}).length) fetchContent(span)
}

async function fetchContent(span) {
  const sid = sessionId.value
  try {
    const data = await api.get(
      `/sessions/${sid}/spans/${span.span_id}/content`,
    )
    // Discard if the route switched sessions while the fetch was in flight.
    if (sessionId.value !== sid) return
    mergeSpans([{ ...span, attributes: data.attributes || {} }])
  } catch { /* sheet keeps the shallow fields */ }
}

// ── Lifecycle ──
// View-local state the composable's resetState can't see — without this a
// session switch leaks the previous session's "N new" chip, an open sheet
// (blank once spans reset), the expanded goal, and the header shadow.
// Filters deliberately persist: carrying a lens across sessions is useful,
// and the header badge keeps it visible.
function resetViewState() {
  newCount.value = 0
  goalOpen.value = false
  hdScrolled.value = false
  enteringIds.value = new Set()
  sheet.value = null
  savedTailScroll = 0
  scope.exit()
  queued.reset()
}

async function init() {
  resetViewState()
  await start()
  await nextTick()
  scrollToBottom(false)
}

// A launch can only navigate to the run's own `sdk-…` id — it is the only id
// that exists before the child names itself. The session is keyed on the
// child's id everywhere else (the transcript on disk, the session list, every
// other reader), so rewrite the URL onto it as soon as the server reports it:
// a link that is reloaded, shared or bookmarked then names what everything
// else calls this session. `replace`, not `push` — the sdk- URL is a staging
// post, not somewhere Back should return to.
watch(() => meta.value.canonical_trace_id, (canon) => {
  const from = route.params.id
  if (!canon || !from || canon === from || route.name !== 'live') return
  // Only rename the session the poll actually loaded. A canonical id left over
  // from the card we just navigated away from would otherwise redirect to it.
  if (sessionId.value !== from) return
  // A successor outranks a rename — both watchers read the same `meta` and can
  // fire in one flush, where `route.params.id` has not moved yet, so both
  // guards pass and the landing page would fall to declaration order.
  //
  // Only when they name DIFFERENT sessions, though. `successor_trace_id` is
  // not clear-only: `register_alias` points `_live_children` at the first
  // child it sees, so a page on a run's own `sdk-…` id carries it from the
  // first poll, equal to the canonical id. Suppressing on that would strand a
  // reloaded or bookmarked `/live/<sdk-id>` on the staging post forever — the
  // rename gets one chance, and `successor_trace_id` never changes again to
  // give it another.
  const heir = meta.value.successor_trace_id
  if (heir && heir !== canon) return
  canonicalizedTo = canon
  router.replace('/live/' + canon)
})

// `/clear` opens the next conversation in the same pane under a new id, which
// this card's poll can never reach: it polls THIS session, and the heir's rows
// land under another.
useSuccessorFollow(() => sessionId.value, () => meta.value.successor_trace_id)

// Re-init only while we're still ON the live route — leaving it also
// changes route.params and would otherwise restart the poll mid-unmount.
// The canonicalising replace above is exempt: it renames the session in view
// rather than switching to another, and re-initialising on it would throw
// away the tail, the scroll position and any open sheet for nothing.
watch(() => route.params.id, (id) => {
  const renamed = !!id && id === canonicalizedTo
  // Cleared before the route-name guard, never after: a latch left standing
  // by a leave would make the next arrival at that same id skip its init and
  // render the previous session's tail.
  canonicalizedTo = null
  if (route.name !== 'live') return
  if (!renamed) init()
})
onMounted(() => {
  // Programmatic listener (not @scroll) — the tail is a scroll region, not
  // a clickable surface; rows carry their own pointer affordance.
  tailEl.value?.addEventListener('scroll', onTailScroll, { passive: true })
  const nowEl = nowZoneRef.value?.$el
  if (nowEl && typeof ResizeObserver !== 'undefined') {
    nowRo = new ResizeObserver(() => onNowZoneResize(nowEl))
    nowRo.observe(nowEl) // fires once on observe → seeds --live-now-h
  }
  init()
})
onUnmounted(() => {
  tailEl.value?.removeEventListener('scroll', onTailScroll)
  nowRo?.disconnect()
  for (const t of enterTimers) clearTimeout(t)
  enterTimers.clear()
  stop()
})
</script>

<template>
  <div class="live-page">
    <div ref="cardEl" class="live-card" data-testid="live-card">
      <header
        class="live-hd"
        :class="{ 'live-hd-scrolled': hdScrolled }"
        data-testid="live-header"
      >
        <div class="live-hd-row">
          <span
            class="live-status-dot"
            :class="headerStatus.cls"
            aria-hidden="true"
          ></span>
          <span class="live-hd-status">{{ headerStatus.label }}</span>
          <span class="live-hd-elapsed">
            <template v-if="runLengthLabel">· {{ runLengthLabel }}</template>
            <template v-if="ended && meta.ended_reason"> · {{ endedReasonLabel(i18n, meta.ended_reason) }}</template>
          </span>
          <span
            v-if="connectionLost"
            class="live-hd-conn"
            data-testid="live-conn-lost"
          >{{ t('sessions.live_session_view.connection_lost') }}</span>
          <span class="live-hd-spacer" aria-hidden="true"></span>
          <Button
            v-if="taskSummary"
            variant="ghost"
            class="live-hd-tasks"
            :class="{ 'live-hd-tasks-active': taskSummary.inProgress > 0 }"
            data-testid="live-tasks-chip"
            :aria-label="t('sessions.live_session_view.open_tasks_aria')"
            @click="openSheet('tasks')"
          >
            <Icon name="list-checks" :size="12" />
            <span class="live-tabnum">{{ taskSummary.done }}/{{ taskSummary.total }}</span>
          </Button>
          <Button
            variant="ghost"
            size="icon"
            class="live-hd-agents"
            data-testid="live-agents-btn"
            :aria-label="t('sessions.live_session_view.open_agents_aria')"
            @click="openSheet('agents')"
          >
            <Icon name="workflow" :size="14" />
            <span
              v-if="liveAgents.runningCount > 0"
              class="live-agent-badge live-tabnum"
              data-testid="live-agents-badge"
            >{{ liveAgents.runningCount }}</span>
          </Button>
          <Button
            v-if="meta.bridge_pane"
            variant="ghost"
            size="icon"
            class="live-hd-btn"
            data-testid="live-terminal-btn"
            :aria-label="t('sessions.live_session_view.peek_terminal_aria')"
            @click="openSheet('terminal')"
          >
            <Icon name="terminal" :size="14" />
          </Button>
          <Button
            v-if="codexConversation && meta.sdk_owned"
            variant="ghost"
            size="icon"
            class="live-hd-btn"
            data-testid="live-config-btn"
            :aria-label="t('sessions.session_config.title')"
            @click="openSheet('config')"
          >
            <Icon name="settings" :size="14" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            class="live-hd-btn"
            data-testid="live-launch-btn"
            :aria-label="t('sessions.live_session_view.launch_aria')"
            @click="openSheet('launch')"
          >
            <Icon name="plus" :size="14" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            class="live-hd-btn"
            data-testid="live-switch"
            :aria-label="t('sessions.live_session_view.switch_session_aria')"
            @click="openSheet('sessions')"
          >
            <Icon name="list" :size="14" />
          </Button>
          <Button
            variant="ghost"
            size="icon"
            class="live-hd-btn"
            data-testid="live-filter"
            :aria-label="t('sessions.live_session_view.filter_aria')"
            @click="openSheet('filter')"
          >
            <Icon name="filter" :size="14" />
            <span v-if="filtersActive" class="live-hd-badge" aria-hidden="true"></span>
          </Button>
        </div>
        <div
          v-if="meta.title"
          class="live-goal cursor-pointer focus-visible:outline-2 focus-visible:outline-blue-500"
          :class="{ 'live-goal-open': goalOpen }"
          data-testid="live-goal"
          role="button"
          tabindex="0"
          :title="t('sessions.live_session_view.goal_title')"
          @click="goalOpen = !goalOpen"
          @keydown.enter="goalOpen = !goalOpen"
          @keydown.space.prevent="goalOpen = !goalOpen"
        >{{ meta.title }}</div>
        <div v-if="metaIdLabel || ctxPct != null" class="live-hd-meta" data-testid="live-hd-meta">
          <span class="live-hd-meta-id">{{ metaIdLabel }}</span>
          <LiveCtxMeter :pct="ctxPct" />
        </div>
      </header>

      <LiveScopeBar
        v-if="scope.scopedAgent"
        :agent="scope.scopedAgent"
        :server-now="meta.server_now || ''"
        :server-now-at="meta.server_now_at || 0"
        @exit="scope.exit"
      />

      <div ref="tailEl" class="live-tail" data-testid="live-tail">
        <!-- Paging is a main-scope concept: an agent's span set is small and
             shown whole, so the fold row is suppressed while scoped. -->
        <Button
          v-if="hasMoreOlder && !scope.scopeId"
          variant="ghost"
          class="live-fold"
          data-testid="live-fold"
          :loading="loadingOlder"
          @click="unfold"
        >{{ t('sessions.live_session_view.fold', { n: n(earlierCount, 'decimal') }) }}</Button>

        <div v-if="error" class="live-empty">{{ error }}</div>
        <div v-else-if="loading && !spans.length" class="live-empty">{{ t('sessions.live_session_view.loading') }}</div>
        <div v-else-if="!spans.length" class="live-empty">{{ t('sessions.live_session_view.no_spans') }}</div>
        <!-- Fetching the agent's own trace is a LOADING state, not the
             terminal empty one below — conflating them would flash "no spans
             captured" for an agent whose spans are still in flight. -->
        <div
          v-else-if="scope.scopeId && scope.scopeLoading && !visibleRows.length"
          class="live-empty"
          data-testid="live-scope-loading"
        >{{ t('sessions.live_session_view.loading') }}</div>
        <!-- Scoped-empty is TERMINAL, not a spinner; the hint distinguishes
             "not loaded" (the roster says spans exist) from "never
             captured". The fold row stays hidden in scope, so the
             not-loaded state carries its own load action as a fallback —
             auto-paging normally resolves this on scope entry already. -->
        <div
          v-else-if="scope.scopeId && !visibleRows.length"
          class="live-empty"
          data-testid="live-scope-empty"
        >
          {{ scope.scopedEmptyHint }}
          <Button
            v-if="scope.scopedSpansExist"
            variant="link"
            size="sm"
            class="live-now-more"
            data-testid="live-scope-load"
            :loading="loadingOlder"
            @click="unfold"
          >{{ t('sessions.live_session_view.load_earlier') }}</Button>
        </div>
        <div v-else-if="!visibleRows.length" class="live-empty">
          {{ t('sessions.live_session_view.no_match') }}
        </div>

        <template v-for="row in visibleRows" :key="row.span_id">
          <LiveTailRow
            :span="row"
            :sub="subagentIds.has(row.parent_id)"
            :caret="row.span_id === caretSpanId"
            :entering="enteringIds.has(row.span_id)"
            @select="onRowSelect"
          />
          <!-- This turn's activity fetch failed past the retry cap; the tail
               below it is incomplete. A muted marker keeps the card honest
               instead of rendering a healthy-looking hole. Clears itself when
               a later refresh succeeds for the root. -->
          <div
            v-if="degradedRootIds.has(row.span_id)"
            class="live-empty live-degraded"
            data-testid="live-degraded"
          >{{ t('sessions.live_session_view.activity_unavailable') }}</div>
        </template>
      </div>

      <Button
        v-if="newCount > 0"
        variant="primary"
        class="live-newchip"
        data-testid="live-newchip"
        @click="jumpToNew"
      >{{ t('sessions.live_session_view.new_chip', { n: newCount }) }}</Button>

      <template v-if="!scope.scopeId">
        <!-- Above the list, not on the row: the row a refusal is about is
             usually the one that just stopped existing. -->
        <div
          v-if="queued.notice"
          class="live-queued-notice"
          data-testid="live-queued-notice"
        >✗ {{ queued.notice }}</div>
        <LiveQueuedChips
          :items="queued.items"
          :busy-ids="queued.busyIds"
          @edit="onQueueEdit"
          @remove="e => queued.remove(e.id)"
        />
      </template>

      <LiveNowZone
        ref="nowZoneRef"
        :spans="scope.mainSpans"
        :ended="ended"
        :active="active"
        :phase="scope.scopeId ? (meta.agent_phase?.[scope.scopeId] || '') : mainPhase"
        :session-id="sessionId || ''"
        :bridge-reachable="!!meta.bridge_reachable"
        :bridge-pane="meta.bridge_pane || ''"
        :sdk-owned="!!meta.sdk_owned"
        :codex="meta.agent_kind === 'codex'"
        :cwd="meta.cwd || ''"
        :server-now="meta.server_now || ''"
        :server-now-at="meta.server_now_at || 0"
        :ctx-pct="ctxPct"
        :live-screen="meta.live_screen || null"
        :scope-agent="scope.scopedAgent"
        :agents-running="liveAgents.runningCount"
        :agents-waiting="liveAgents.waitingCount"
        @open-response="s => openSheet('message', s)"
        @open-question="s => openSheet('qa', s)"
        @exit-scope="scope.exit"
        @open-sheet="openSheet"
      />

      <LiveSheet v-model:open="sheetOpen" :title="sheetTitle" :copy-payload="sheetCopy">
        <template v-if="sheetKind === 'message'">
          <MarkdownContent :markdown="sheetSpan?.attributes?.text || ''"
                           :session-id="codexConversation ? sheetSpan?.trace_id || sessionId : ''"
                           :session-cwd="meta.cwd || ''" />
        </template>

        <SessionConfigPanel
          v-else-if="sheetKind === 'config'"
          :session-id="sessionId"
          :fields="TURN_OPTION_FIELDS"
        />

        <template v-else-if="sheetKind === 'detail'">
          <dl v-if="detailAttrs.length" class="live-attrs">
            <template v-for="[k, v] in detailAttrs" :key="k">
              <dt>{{ k }}</dt>
              <dd>{{ v }}</dd>
            </template>
            <dt>{{ 'span_id' }}</dt>
            <dd>{{ sheetSpan?.span_id }}</dd>
            <template v-if="sheetSpan?.duration_ms">
              <dt>{{ t('sessions.live_session_view.duration') }}</dt>
              <dd>{{ fmtDuration(sheetSpan.duration_ms) }}</dd>
            </template>
          </dl>
          <p v-else class="live-empty">{{ t('sessions.live_session_view.loading_attrs') }}</p>
        </template>

        <template v-else-if="sheetKind === 'qa'">
          <LiveQaSheet
            v-if="sheetSpan"
            :span="sheetSpan"
            :session-id="sessionId || ''"
            :bridge-reachable="!!meta.bridge_reachable"
            :sdk-owned="!!meta.sdk_owned"
            @answered="closeSheet"
          />
        </template>

        <template v-else-if="sheetKind === 'agents'">
          <LiveAgentSheet
            :running-agents="liveAgents.runningAgents"
            :finished-agents="liveAgents.finishedAgents"
            :server-now="meta.server_now || ''"
            :server-now-at="meta.server_now_at || 0"
            @view-agent="a => openSheet('agent', a)"
            @scope="a => { scope.enter(a.agentId); closeSheet() }"
          />
        </template>

        <template v-else-if="sheetKind === 'agent'">
          <LiveAgentDetail
            :agent="liveAgents.agents.find(a => a.agentId === sheet?.agentId) || null"
            :server-now="meta.server_now || ''"
            :server-now-at="meta.server_now_at || 0"
          />
        </template>

        <template v-else-if="sheetKind === 'tasks'">
          <LiveTaskSheet
            :tasks="meta.task_list?.final || []"
            :agents="meta.agent_roster || []"
          />
        </template>

        <template v-else-if="sheetKind === 'sessions'">
          <LiveSessionPicker :current-id="sessionId" @select="onPickSession" />
        </template>

        <template v-else-if="sheetKind === 'launch'">
          <LiveLaunchSheet :resume-from="sessionId || ''" @launched="onLaunched" />
        </template>

        <template v-else-if="sheetKind === 'terminal'">
          <LiveTerminalSheet
            :session-id="sessionId || ''"
            :bridge-pane="meta.bridge_pane || ''"
          />
        </template>

        <template v-else-if="sheetKind === 'filter'">
          <Input
            v-model="filterQuery"
            type="search"
            :placeholder="t('sessions.live_session_view.search_placeholder')"
            :aria-label="t('sessions.live_session_view.search_aria')"
          />
          <div class="live-chips">
            <Button
              v-for="c in CATEGORIES"
              :key="c.id"
              variant="ghost"
              size="sm"
              class="live-chip"
              :class="{ 'live-chip-on': filterCat === c.id }"
              @click="filterCat = c.id"
            >
              <span class="live-dot" :class="c.dotClass"></span>
              {{ c.label }}
              <span class="live-chip-n">{{ counts[c.id] }}</span>
            </Button>
          </div>
          <div class="live-toggle-row">
            <Checkbox v-model="showSystem" data-testid="live-toggle-system">
              {{ t('sessions.live_session_view.show_system') }}
              <span class="live-toggle-hint">
                {{ t(showSystem
                  ? 'sessions.live_session_view.system_shown'
                  : 'sessions.live_session_view.system_hidden', { n: hiddenSystemCount }) }}
              </span>
            </Checkbox>
          </div>
        </template>
      </LiveSheet>
    </div>
  </div>
</template>

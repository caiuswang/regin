import { computed, ref, shallowRef, watch } from 'vue'
import api from '../api'
import { notificationTier } from '../constants/inboxTypes'
import { useNotificationPrefs } from './useNotificationPrefs'
import { useOsNotifications } from './useOsNotifications'
import { setInterests, useRealtime } from './useRealtime'
import { formatter } from '../i18n/active.js'
import { fmtDuration } from '../utils/time.js'
import { askQuestions, answerPayload } from '../utils/blockerAsk'

// The notification state machine: one live tier-1 blocker, a bounded stack of
// tier-2 toasts, and the set of messages that popped and were folded away.
// Module-singleton because the surfaces it drives (banner, toast host, sidebar
// badge, sessions list) mount in different places but must agree on one state
// — two copies would let a toast outlive the banner that answered it.
//
// The scenarios this has to survive, and where each is handled:
//
//   multi-tab                 → one leader holds the stream, followers read its
//                               BroadcastChannel relay (useRealtime)
//   acted on in another tab   → `resolved` frames retire the surfaces here
//   answered in the terminal  → same, via the loopback trigger
//   redelivery of one message → `seen` set; a message pops at most once
//   superseded prompt         → replaces the banner, keeps the waiting clock
//   stream down, then back    → `hydrate()` re-reads the unread feed on connect
//   blocker for a dead session→ liveness-gated, like the inbox decision surfaces
//   optimistic action fails   → the surface is restored, not silently eaten
//   logout / user switch      → `reset()` drops every timer and every row

// Folding a blocker cannot resolve it, so the fold collapses the detail into
// the strip and stays folded until the user reopens it — it never auto-pops.
// Dismissing is the separate, server-backed "never show this decision again".
const RESUMED_LINGER_MS = 6_000
const RETRY_AFTER_MS = 2_000
// The stream is the fast path, but a frame can be missed (laptop asleep, SSE
// down, a resolution that landed while no server was up). While a decision is
// showing, reconcile against server truth on a slow cadence so a banner can
// never outlive its answer by more than a minute.
const RECONCILE_MS = 60_000

// The `resolved` frame's vocabulary, mirrored from `_retire` in
// web/blueprints/trace/agent_messages.py (and pinned there by
// `test_every_retire_reason_is_one_the_client_knows`). An unrecognised reason
// retires nothing at all: the frame came from a producer this build does not
// understand, and guessing would be how a surface goes missing.
const KNOWN_REASONS = new Set(['read', 'hidden', 'dismissed'])
// `dismissed` = the prompt was answered (only `store.dismiss_keyed` knows
// that); `hidden` = a human closed the card, which is the sole escape from a
// banner whose session died mid-prompt. Everything else leaves the banner up.
const BLOCKER_RETIRING_REASONS = new Set(['dismissed', 'hidden'])

const toasts = ref([])
// Ids, not a counter: "mark all read" and a single retire both have to subtract
// exactly the right rows, which a bare number cannot do.
const foldedIds = ref(new Set())
// EVERY decision waiting, not the newest one. Several agents park at once and
// a single slot silently dropped all but the last — the banner pages through
// this list instead. Oldest first: the longest-parked agent is next to answer.
const blockers = shallowRef([])
// The dismissed parks, whole. The banner never reads these — dismissing is
// "stop interrupting me" — but the session detail page answers the park of
// the session it shows, and a park never expires.
const silenced = shallowRef([])
// Every session holding a live park, dismissed cards included — the banner's
// list cannot answer this because dismissing removes a card from it. A park
// never expires, so the "awaiting decision" marker on the sessions list is the
// operator's way back to a question they silenced but still have to answer.
const parkedTraceIds = shallowRef([])
const blockerIndex = ref(0)
const blockerFolded = ref(false)
// The decision itself now lives in a pop-out; the banner is only the flag that
// one is waiting. Kept here rather than in the component so the strip, the
// banner and the mobile bar all open the SAME surface, and so an arriving
// blocker can raise it under the `autoPopout` pref.
const popoutOpen = ref(false)
// cardKey → the per-question answers the operator has staged but not yet sent,
// `[{kind: 'option'|'free', index, label, text}, …]` positional by question.
// Selection is deliberately separate from delivery: the previous banner sent on
// the first click, so a mis-tap answered the agent with no way back. An ARRAY
// rather than one index because a multi-question ask is one park behind one
// Submit — every tab has to be staged before anything reaches the agent.
const choices = ref({})
// Same shape, for the session detail page's inline form. Separate because the
// pop-out drops its whole selection on close, and closing a modal must not
// wipe a draft staged on a different surface.
const inlineChoices = ref({})
const sendingApprovals = ref(new Set())
const approvalDeliveryError = ref(null)
const resumedTraceId = ref(null)
const suppressed = ref(false)
const now = ref(Date.now())

// trace_id → when that agent first parked. Held outside the rows because the
// rows are replaced wholesale on every refresh, and the clock must measure how
// long the AGENT has waited, not how long this copy of the row has existed.
const parkedSince = new Map()

// `refreshBlockers`'s response REPLACES the list, so a response that left the
// server before a `resolved` frame arrived would re-install the card that
// frame just retired — the banner re-asking an answered question. A monotonic
// generation makes the newest request the only one allowed to land.
//
// Nothing else is needed to protect a row raised mid-flight: `raiseBlocker`
// bumps this counter synchronously, so every refresh in flight when a frame
// lands is already superseded, and the refresh the raise itself triggers is
// the one that answers. If THAT response omits the row, the server has been
// asked and said the card is not live — which is authoritative, and dropping
// it is correct.
let refreshGen = 0

// Every message id this tab has already surfaced. A reconnect replays nothing,
// but the leader/follower relay and a same-tab hydrate can both offer the same
// row, and a message must never pop twice.
const seen = new Set()

const foldTimers = new Map()

let reconcileTimer = null
let resumedTimer = null
let clockTimer = null
let started = false
let openHandler = null

// ── Derived ────────────────────────────────────────────────────────

export const folded = computed(() => foldedIds.value.size)
export const blockerCount = computed(() => blockers.value.length)
// The index is clamped rather than stored trusted: a refresh that drops the
// row being viewed must land on a neighbour, never on `undefined`.
export const blockerPos = computed(
  () => Math.min(blockerIndex.value, Math.max(0, blockers.value.length - 1)))
export const blocker = computed(() => blockers.value[blockerPos.value] || null)

// A Set, not the one visible row's id: the list highlight has to flag EVERY
// parked session at once, and it is read on a page the banner may not be
// paging to. Alias ids included: an SDK run's card carries the sdk- id, but
// the sessions list shows its CLI child's row — the highlight must match
// whichever id the visible row happens to carry.
export const awaitingTraceIds = computed(() => new Set([
  ...blockers.value
    .flatMap(b => [b.trace_id, ...(b.alias_trace_ids || [])])
    .filter(Boolean),
  ...parkedTraceIds.value,
]))

// `parked` is server truth about which sessions hold a live park, so it
// REPLACES the set rather than merging — a park that has been answered has to
// stop flagging its row. The `since` stamps ride into the same map the banner
// uses, so a dismissed park still reports how long it has really waited.
function applyParked(parked) {
  const fresh = []
  for (const p of parked) {
    if (!p || !p.trace_id) continue
    fresh.push(p.trace_id)
    if (!parkedSince.has(p.trace_id)) {
      parkedSince.set(p.trace_id, messageStamp({ created_at: p.since }))
    }
  }
  parkedTraceIds.value = fresh
}

export const bannerVisible = computed(
  () => !!blocker.value && !blockerFolded.value && !suppressed.value)
export const stripVisible = computed(
  () => !!blocker.value && blockerFolded.value && !suppressed.value)

// NOT gated on `suppressed`: suppression means "you are already looking at the
// queue", which is a reason not to raise the banner unasked — but the pop-out
// is only ever open because someone opened it, and closing it out from under a
// navigation would discard a selection they had already made.
export const popoutVisible = computed(() => popoutOpen.value && !!blocker.value)

// (trace_id, msg_key) is the identity `sameCard` and `store.dismiss_keyed`
// retire by — but a SELECTION is only valid for the exact prompt it was made
// against, so `version` is part of this key too. A re-prompt supersedes in
// place under the same key; without the version a pending pick survived into
// the new prompt and left Send armed with the OLD option index against a
// different list of options. NOT the message id: a card assembled for a park
// no emit produced a row for carries `id: null`, so every stub would collide.
function cardKey(card) {
  return card ? `${card.trace_id}::${card.msg_key}::${card.version || 1}` : ''
}

export const blockerAnswers = computed(
  () => choices.value[cardKey(blocker.value)] || [])

function draftsOf(surface) {
  return surface === 'inline' ? inlineChoices : choices
}

export function answersFor(card, surface = 'popout') {
  return draftsOf(surface).value[cardKey(card)] || []
}

function keepDrafts(live) {
  for (const drafts of [choices, inlineChoices]) {
    drafts.value = Object.fromEntries(
      Object.entries(drafts.value).filter(([key]) => live.has(key)))
  }
}

function dropDrafts(card, stores = [choices, inlineChoices]) {
  const key = cardKey(card)
  for (const drafts of stores) {
    if (!(key in drafts.value)) continue
    const next = { ...drafts.value }
    delete next[key]
    drafts.value = next
  }
}

function matchesTrace(card, traceId) {
  return card.trace_id === traceId || (card.alias_trace_ids || []).includes(traceId)
}

// Every pending request of one session, silenced ones included — the inline
// surface on that session's detail page.
export function requestsForTrace(traceId) {
  if (!traceId) return []
  return [...blockers.value, ...silenced.value].filter(b => matchesTrace(b, traceId))
}

// "45s", then "3m 5s" — minutes never roll up into hours.
const WAITED = { largest: 'minute', parts: 2, sep: ' ', trim: false, ms: false }

function waitedFor(row) {
  const since = row && parkedSince.get(row.trace_id)
  if (!since) return ''
  const secs = Math.max(1, Math.round((now.value - since) / 1000))
  return fmtDuration(secs * 1000, WAITED)
}

export const blockerWaitedFor = computed(() => waitedFor(blocker.value))

// How long a *named* session has been parked — the sessions list flags rows
// the banner is not currently paging to.
export function waitedForTrace(traceId) {
  return waitedFor({ trace_id: traceId })
}

export function showBlockerAt(index) {
  const total = blockers.value.length
  if (!total) return
  blockerIndex.value = ((index % total) + total) % total
}

export function nextBlocker() { showBlockerAt(blockerPos.value + 1) }
export function prevBlocker() { showBlockerAt(blockerPos.value - 1) }

// ── Ingest ─────────────────────────────────────────────────────────

function ingest(message, { replay = false } = {}) {
  if (!message?.id || message.is_test) return
  // A superseded card keeps its id, so version is part of the identity — a new
  // prompt under the same `msg_key` must be allowed to interrupt again.
  const fingerprint = `${message.id}:${message.version || 1}`
  if (seen.has(fingerprint)) return
  seen.add(fingerprint)

  const tier = notificationTier(message.msg_type)
  if (tier === 1) {
    raiseBlocker(message, replay)
    return
  }
  // Replayed history is context, not news: it must never pop or reach the OS,
  // or reconnecting after lunch would fire a dozen banners at once.
  if (replay || tier === 3 || suppressed.value) return
  osNotify(message, tier)
  pushToast(message)
}

// A tier-1 frame off the stream. It carries the inbox row but not the parked
// span, so the options and the answer channel are unknown until `refreshBlockers`
// lands — the row goes up immediately (the agent is stopped NOW) and is
// enriched a moment later rather than waiting for the round trip.
function raiseBlocker(message, replay) {
  stampParked(message)
  const next = blockers.value.filter(b => !sameCard(b, message))
  next.push({ options: [], answerable: null, ...message })
  blockers.value = next
  // A fresh decision reopens a folded banner: the fold was about the
  // decisions the user had already seen, not this one.
  blockerFolded.value = false
  resumedTraceId.value = null
  if (!replay) osNotify(message, 1)
  // Opt-in: raising a modal unasked steals focus from whatever the operator was
  // typing. Replayed history never raises it (reconnecting after lunch would
  // stack a dozen), nor does a page that already suppresses the banner — the
  // queue is on screen there, so the modal would cover its own list.
  const { prefs } = useNotificationPrefs()
  if (!replay && prefs.autoPopout && !suppressed.value) popoutOpen.value = true
  refreshBlockers()
}

// One card per (session, key) — a re-prompt supersedes rather than stacks,
// which is the same identity `store.dismiss_keyed` retires by.
function sameCard(a, b) {
  return a.trace_id === b.trace_id && a.msg_key === b.msg_key
}

// The clock measures how long the AGENT has been parked, so a re-prompt in a
// session that was already waiting keeps counting from the first one. Alias
// ids get the same stamp: `waitedForTrace` is asked about the id on the
// visible sessions row, which for an SDK run is the CLI child's.
function stampParked(message) {
  for (const id of [message.trace_id, ...(message.alias_trace_ids || [])]) {
    if (id && !parkedSince.has(id)) parkedSince.set(id, messageStamp(message))
  }
}

// Server-stamped so a re-hydrated blocker shows how long it has *really* been
// waiting, not how long this tab has been open.
function messageStamp(message) {
  const parsed = message.created_at ? new Date(message.created_at) : null
  return parsed && !Number.isNaN(parsed.getTime()) ? parsed.getTime() : Date.now()
}

function pushToast(message) {
  const { prefs } = useNotificationPrefs()
  if (!prefs.toastsEnabled) return
  // A superseded card keeps its id, so a version that folded earlier is still
  // in the fold set; leaving it there would count the very toast now on screen.
  unfold(id => id === message.id)
  const next = [{ ...message, at: Date.now() }, ...toasts.value.filter(t => t.id !== message.id)]
  toasts.value = next.slice(0, prefs.maxToasts)
  for (const overflow of next.slice(prefs.maxToasts)) addFolded(overflow.id)
  armFold(message.id)
}

// Kept per message so a toast that leaves and comes back (an optimistic
// mark-read the server rejected) is re-armed rather than left on screen for
// good by a timer that already fired against nothing.
function armFold(id) {
  const { prefs } = useNotificationPrefs()
  clearTimeout(foldTimers.get(id))
  foldTimers.set(id, setTimeout(() => fold(id), prefs.toastDurationSec * 1000))
}

function disarmFold(id) {
  clearTimeout(foldTimers.get(id))
  foldTimers.delete(id)
}

function osNotify(message, tier) {
  // A blocker interrupts even on a page that suppresses the in-app banner —
  // suppression means "you are already looking at the queue", which is not
  // true of the OS surface when the tab is behind another window.
  if (tier !== 1 && suppressed.value) return
  useOsNotifications().post(message, { onOpen: (m) => openHandler?.(m) })
}

// ── Retire ─────────────────────────────────────────────────────────

function addFolded(id) {
  // Folded is terminal for the card, so its fold timer has nothing left to do.
  disarmFold(id)
  const next = new Set(foldedIds.value)
  next.add(id)
  foldedIds.value = next
}

function unfold(predicate) {
  const next = new Set([...foldedIds.value].filter(id => !predicate(id)))
  if (next.size !== foldedIds.value.size) foldedIds.value = next
}

// A toast that times out folds into the badge — it is still unread, so the
// count must not drop. Dismissing (✕) and opening it are the same promise:
// hide the card, keep the row unread, and keep it counted in the Inbox badge.
function fold(id) {
  disarmFold(id)
  if (!toasts.value.some(t => t.id === id)) return
  toasts.value = toasts.value.filter(t => t.id !== id)
  addFolded(id)
}

// Take the card away without counting it: only for a message that is no
// longer unread (marked read here, or retired by another tab).
function drop(id) {
  disarmFold(id)
  toasts.value = toasts.value.filter(t => t.id !== id)
}

function matches(message, payload) {
  if (payload.all) return true
  if (payload.message_ids?.includes(message.id)) return true
  return !!payload.msg_key && payload.trace_id === message.trace_id
    && payload.msg_key === message.msg_key
}

// Another tab — or the terminal, via the loopback trigger — handled it. The
// surfaces here have to clear without the user clicking anything.
function retire(payload) {
  if (!payload || !KNOWN_REASONS.has(payload.reason)) return
  toasts.value = toasts.value.filter(t => !matches(t, payload))
  if (payload.all) foldedIds.value = new Set()
  else if (payload.message_ids?.length) {
    const gone = new Set(payload.message_ids)
    unfold(id => gone.has(id))
  }
  // Fail CLOSED on the blocker. Only two reasons may retire it, and only one
  // of them may claim the agent resumed — see `_retire` in
  // web/blueprints/trace/agent_messages.py. Anything else (a `read`, an
  // unknown reason, a producer that sent none) leaves the banner up: a banner
  // wrongly shown is noise, a banner wrongly cleared silently loses a stopped
  // agent, and the row is then out of the unread feed so `hydrate()` can never
  // bring it back.
  const retiresBlocker = BLOCKER_RETIRING_REASONS.has(payload.reason)
  if (!retiresBlocker) return
  const gone = [...blockers.value, ...silenced.value].filter(b => matches(b, payload))
  for (const row of gone) {
    clearBlocker(row, payload.reason === 'dismissed'
      ? { resumed: true } : { resumed: false, silence: true })
  }
  // The card is gone from THIS tab's list, but whether the agent is still
  // parked is the server's to say: a dismissal silences a park that is still
  // live, and a session can hold a second one the frame said nothing about.
  // Re-read rather than infer, or the "awaiting decision" marker either
  // outlives the park or vanishes while it waits.
  if (gone.length) refreshBlockers()
}

// `resumed` is a claim about the agent, so only a real resolve may make it.
//
// Scoped to ONE card, not to the session: a session can hold a live
// `permission-pending` AND a live `plan-pending` at once (separate emit paths
// in event_notify.py, and `list_decision_messages` does not dedup per trace).
// Retiring by trace_id dropped both, so answering the permission prompt
// silently took away the plan banner for an agent that was still stopped.
//
// `silence` is a dismissal, not a resolve: the park is still live, so the card
// moves to `silenced` — where the session detail page still answers it — and
// keeps its inline draft. Only the pop-out's selection goes.
function clearBlocker(card, { resumed = true, silence = false } = {}) {
  // Supersede any refresh already in flight: it read the feed BEFORE this
  // resolution, and letting its response land would re-install the card the
  // operator (or another tab) just retired. The raise path bumps the same
  // generation for the mirror-image race.
  refreshGen += 1
  const traceId = card?.trace_id
  const remaining = blockers.value.filter(b => !sameCard(b, card))
  // Keep the reader on the card they were looking at: dropping row 1 of 4 must
  // not silently advance them past row 2 unread.
  const wasBefore = blockers.value
    .slice(0, blockerPos.value)
    .filter(b => sameCard(b, card)).length
  blockers.value = remaining
  silenced.value = [
    ...silenced.value.filter(b => !sameCard(b, card)),
    ...(silence ? [{ ...card, dismissed: true }] : []),
  ]
  blockerIndex.value = Math.max(0, blockerPos.value - wasBefore)
  // The clock is per-session and the sibling card still needs it. Aliases
  // clear with it, or a later re-park would inherit this park's clock.
  const held = new Set(remaining.flatMap(
    b => [b.trace_id, ...(b.alias_trace_ids || [])]))
  for (const id of [traceId, ...(card?.alias_trace_ids || [])]) {
    if (id && !held.has(id)) parkedSince.delete(id)
  }
  dropDrafts(card, silence ? [choices] : [choices, inlineChoices])
  if (!remaining.length) {
    blockerFolded.value = false
    popoutOpen.value = false
  }
  // Nor may the row read "resumed" while the session's other prompt is parked.
  if (!traceId || !resumed) return
  if (remaining.some(b => b.trace_id === traceId)) return
  resumedTraceId.value = traceId
  clearTimeout(resumedTimer)
  resumedTimer = setTimeout(() => {
    if (resumedTraceId.value === traceId) resumedTraceId.value = null
  }, RESUMED_LINGER_MS)
}

// ── Actions ────────────────────────────────────────────────────────

// Fold hides the DETAIL, not the decision: the strip stays up, still counted,
// until the user reopens it or the queue empties. No timer — an auto-reopen
// took the choice back out of the user's hands 45 seconds after they made it.
function foldBlocker() {
  if (!blocker.value) return
  blockerFolded.value = true
  // Folding is "not now", so it takes the pop-out down with it — leaving the
  // modal over a banner that is no longer there would strand the operator on a
  // surface with nothing behind it. The half-made selection goes too: coming
  // back later to a pre-armed Send is how a stale pick gets delivered.
  closePopout()
}

function openPopout() {
  if (blocker.value) popoutOpen.value = true
}

function closePopout() {
  popoutOpen.value = false
  choices.value = {}
}

// What every "Answer" control does, wherever it sits: the banner cannot answer
// anything on its own any more, so unfolding without opening the pop-out would
// make the strip's button a no-op that just swaps one flag for another.
function openDecision() {
  blockerFolded.value = false
  openPopout()
}

function setBlockerAnswer(card, at, answer, surface = 'popout') {
  if (!card) return
  const drafts = draftsOf(surface)
  const key = cardKey(card)
  const next = [...(drafts.value[key] || [])]
  next[at] = answer
  drafts.value = { ...drafts.value, [key]: next }
}

// Dismiss is the "never show this decision again" promise — server-backed
// (`dismissed_at`), so it survives reloads and clears every other tab with
// reason `hidden`, which claims nothing about the agent. Optimistic but
// reversible: a card the server never dismissed must not vanish silently.
async function dismissBlocker(row) {
  if (!row?.id) return
  clearBlocker(row, { resumed: false, silence: true })
  try {
    await api.post(`/agent-messages/${row.id}/dismiss`)
  } catch {
    stampParked(row)
    silenced.value = silenced.value.filter(b => !sameCard(b, row))
    blockers.value = [...blockers.value, row]
  }
}

// Optimistic, but reversible: hiding a card the server never marked read would
// lose it silently — the badge would still count it with nothing left to click.
// The blocker is deliberately untouched: marking a parked agent's question read
// is not answering it, so its banner outlives the acknowledgement.
async function markRead(id) {
  const restore = toasts.value.find(t => t.id === id)
  drop(id)
  try {
    await api.post('/agent-messages/read', { ids: [id] })
  } catch {
    if (!restore) return
    toasts.value = [restore, ...toasts.value]
    armFold(id)
  }
}

// ── Answering, from wherever the operator happens to be ────────────

// The banner's option buttons and allow/deny run the SAME two endpoints the
// /live sheet does — there is no second delivery path to keep in step. What
// the banner adds is reach: the agent is stopped, and making the operator
// first navigate to /live to say "yes" is the whole complaint.
//
// The card is retired ONLY on `delivered: true`. A refused or failed send
// leaves the agent parked, so a banner that closed anyway would be a surface
// claiming an answer that never arrived.
async function deliver(row, path, payload) {
  if (!row?.trace_id) return { delivered: false, detail: formatter().t('misc.use_notification_center.no_session') }
  let res = null
  try {
    res = await api.post(`/sessions/${row.trace_id}/${path}`, payload)
  } catch {
    res = null
  }
  if (res?.delivered) clearBlocker(row, { resumed: true })
  return res || { delivered: false, detail: formatter().t('misc.use_notification_center.send_failed') }
}

// `option_index` is the span's own ordering, carried through from
// `blockers._options_of` — never a position in some re-sorted client list, or
// the bridge picks a different entry than the one that was clicked.
function answerBlocker(row, option) {
  return deliver(row, 'bridge-answer', {
    option_index: option.index, label: option.label,
    tool_use_id: row.codex_input ? row.span_id : undefined,
  })
}

// One POST for the whole ask, never one per tab. The select TUI is tabbed
// behind a single Submit, so `deliver_answers` walks it server-side and
// presses that Submit; a client-side per-question loop that dropped a
// round-trip would leave the form half filled and the agent still parked.
function answerBlockerAll(row, answers) {
  return deliver(row, 'bridge-answer', {
    answers, tool_use_id: row.codex_input ? row.span_id : undefined,
  })
}

// The staged answers of one ask, as ONE delivery. Only a plain single pick on
// a one-question ask takes the flat legacy shape; a typed answer, a
// multi-select set and every multi-question ask need the `answers` array,
// whose walk is what presses the TUI's mandatory final "Submit answers".
function answerBlockerStaged(row, staged) {
  const questions = askQuestions(row)
  if (questions.length === 1 && staged[0]?.kind === 'option') {
    return answerBlocker(row, { index: staged[0].index, label: staged[0].label })
  }
  const confirm = questions.length > 1
  return answerBlockerAll(row, questions.map(
    (question, at) => answerPayload(question, staged[at], { confirm })))
}

function decideBlocker(row, behavior, reason) {
  if (row.approval || row.message_approval) return decideApproval(row, behavior)
  return deliver(row, 'bridge-decide', {
    behavior, reason: reason || undefined,
    tool_use_id: row?.span_id || undefined,
  })
}

function approvalSending(row) {
  return sendingApprovals.value.has(cardKey(row))
}

async function decideApproval(row, behavior) {
  const external = row.message_approval
  const options = external?.decision_options || row.decision_options
  if (!options.includes(behavior) || approvalSending(row)) {
    return { delivered: false }
  }
  const key = cardKey(row)
  sendingApprovals.value.add(key)
  let result
  try {
    const session = `/sessions/${encodeURIComponent(row.trace_id)}`
    const response = external
      ? await api.post(`${session}/external-codex-approval`, { target: external.target, decision: behavior })
      : await api.post(`${session}/bridge-decide`, { behavior, tool_use_id: row.approval.target })
    result = response?.body || response
  } catch {
    result = { delivered: false }
  }
  if (result?.request_closed) clearBlocker(row, { resumed: false })
  if (!result?.delivered) {
    approvalDeliveryError.value = {
      session: row.session_title || row.trace_id,
      requestId: JSON.stringify(external ? external.target.requestId : row.approval.requestId),
      detail: result?.detail || formatter().t('misc.blocker_actions.send_failed'),
    }
  }
  await refreshBlockers()
  sendingApprovals.value.delete(key)
  return result || { delivered: false }
}

function reset() {
  toasts.value = []
  foldedIds.value = new Set()
  seen.clear()
  parkedSince.clear()
  sendingApprovals.value.clear()
  approvalDeliveryError.value = null
  for (const timer of foldTimers.values()) clearTimeout(timer)
  foldTimers.clear()
  clearInterval(reconcileTimer)
  reconcileTimer = null
  clearTimeout(resumedTimer)
  clearInterval(clockTimer)
  clockTimer = null
  // The LIST, not `blocker` — that is a computed, so assigning to it is a
  // silent no-op in a production build and the previous user's question, its
  // session title and its live option buttons survived a 401.
  blockers.value = []
  silenced.value = []
  parkedTraceIds.value = []
  blockerIndex.value = 0
  // Anything still in flight resolved against the user who just went away.
  refreshGen += 1
  blockerFolded.value = false
  popoutOpen.value = false
  choices.value = {}
  inlineChoices.value = {}
  resumedTraceId.value = null
  started = false
  // `suppressed` and `openHandler` are deliberately NOT cleared: they are
  // registrations from still-mounted components (the route watcher, the toast
  // host), not per-user data. Clearing them on a 401 that does not unmount the
  // app would silently un-suppress /inbox and make OS-notification clicks
  // no-ops, with nothing left to re-register them.
}

// ── Hydration ──────────────────────────────────────────────────────

// The parked set, read from the server. This is the ONLY leg that survives a
// reload: the stream delivers a frame once, so a tab that opens after the
// prompt fired — or simply navigates to a page that mounts the banner — has no
// other way to learn an agent is stopped. It is not a poll; it runs on mount,
// on route entry, on stream reconnect, and when a tier-1 frame needs enriching
// with the span data a frame cannot carry.
//
// The rows are server truth (options, answer channel, liveness), so they
// REPLACE local state rather than merging into it — a card the server no
// longer lists has been answered or its session has gone, and either way the
// banner must stop claiming it.
async function refreshBlockers({ retries = 1 } = {}) {
  const generation = ++refreshGen
  let rows = null
  let silencedRows = []
  let parked = []
  try {
    const data = await api.get('/agent-messages/blockers')
    rows = data.blockers || []
    silencedRows = data.silenced || []
    parked = data.parked || []
  } catch {
    // The stream's own row stands — but a row raised off a frame is on screen
    // WITHOUT its options or its answer channel until an enrichment lands, and
    // while the stream is healthy nothing else re-reads. So retry once rather
    // than strand a live decision in the read-only branch until the operator
    // happens to navigate. Skipped when superseded: a newer refresh owns it.
    if (retries > 0 && generation === refreshGen) {
      setTimeout(() => refreshBlockers({ retries: retries - 1 }), RETRY_AFTER_MS)
    }
    return
  }
  // A newer refresh already answered this question; this response is history.
  // Without the guard, a reply that left the server before a `resolved` frame
  // arrived would re-install the card that frame had just retired — the
  // banner re-asking a question the operator already answered.
  if (generation !== refreshGen) return
  applyParked(parked)
  const anchor = blocker.value
  for (const row of rows) {
    stampParked(row)
    seen.add(`${row.id}:${row.version || 1}`)
  }
  blockers.value = rows
  silenced.value = silencedRows
  const kept = new Set([...rows, ...silencedRows].flatMap(
    r => [r.trace_id, ...(r.alias_trace_ids || [])]))
  for (const id of [...parkedSince.keys()]) {
    if (!kept.has(id)) parkedSince.delete(id)
  }
  // A card the server no longer lists takes its half-made selection with it.
  // The key is (trace_id, msg_key), so a re-park under the same key in that
  // session would otherwise inherit a pre-armed Send from the last prompt.
  keepDrafts(new Set([...rows, ...silencedRows].map(cardKey)))
  // Hold the reader on the card they were reading, wherever it moved to.
  const at = anchor ? rows.findIndex(r => sameCard(r, anchor)) : -1
  blockerIndex.value = at >= 0 ? at : 0
  // Not just `blockerFolded`: this is the path an answer-in-the-terminal takes
  // when its `resolved` frame is missed, so it empties the queue WITHOUT going
  // through `clearBlocker`. Leaving `popoutOpen` set meant the next arriving
  // blocker raised a modal that stole focus — against `autoPopout: false`.
  if (!rows.length) {
    blockerFolded.value = false
    closePopout()
  }
}

// Tier-2 history for the badge's fold accounting. Replayed, so nothing pops:
// reconnecting after lunch must not fire a dozen toasts at once.
async function hydrateToasts() {
  try {
    const data = await api.get('/agent-messages/inbox?unread=true&limit=50')
    for (const row of [...(data.messages || [])].reverse()) {
      if (notificationTier(row.msg_type) === 1) {
        // Blockers come from `/blockers`, which knows liveness and options;
        // marking them seen here stops a later stream replay re-raising a
        // stale one behind the server's back.
        seen.add(`${row.id}:${row.version || 1}`)
        continue
      }
      ingest(row, { replay: true })
    }
  } catch { /* a failed hydrate leaves the stream as the only source — fine */ }
}

async function hydrate() {
  await Promise.all([refreshBlockers(), hydrateToasts()])
}

// ── Wiring ─────────────────────────────────────────────────────────

// Lowering the cap has to bite immediately; the excess folds rather than
// vanishing, so the badge still accounts for it.
const { prefs: livePrefs } = useNotificationPrefs()
watch(() => livePrefs.maxToasts, (max) => {
  if (toasts.value.length <= max) return
  for (const overflow of toasts.value.slice(max)) addFolded(overflow.id)
  toasts.value = toasts.value.slice(0, max)
})

// Runs only while a decision is actually showing — an idle tab polls nothing.
watch(blockerCount, (count) => {
  if (count > 0 && !reconcileTimer) {
    reconcileTimer = setInterval(() => refreshBlockers(), RECONCILE_MS)
  } else if (!count && reconcileTimer) {
    clearInterval(reconcileTimer)
    reconcileTimer = null
  }
})

export function useNotificationCenter() {
  if (!started && api.getToken()) {
    started = true
    clockTimer = setInterval(() => { now.value = Date.now() }, 1000)
    api.onUnauthorized(reset)
    hydrate()
    useRealtime('notification-center', {
      // The badge itself is another subscriber's job, but zero unread is the
      // one count that contradicts local state: nothing can still be folded
      // away if there is nothing left unread (a retention prune, say, deletes
      // rows without ever sending a `resolved`).
      receive: (counts) => {
        if (!counts.inbox_unread) foldedIds.value = new Set()
      },
      refresh: hydrate,
      onSubscribed: refreshBlockers,
      onEvent: (name, payload) => {
        if (name === 'notification') ingest(payload)
        else if (name === 'resolved') retire(payload)
        else if (name === 'codex_approvals_changed') refreshBlockers()
      },
    })
    setInterests('notification-center', ['codex-approvals'])
  }
  return {
    toasts, folded, blocker, blockers, silenced, blockerFolded, resumedTraceId,
    suppressed, awaitingTraceIds, bannerVisible, stripVisible,
    popoutVisible, blockerAnswers,
    blockerWaitedFor, waitedForTrace, blockerCount, blockerPos,
    ingest, retire, fold, drop, markRead, reset, hydrate, refreshBlockers,
    foldBlocker, dismissBlocker, clearBlocker,
    openPopout, closePopout, openDecision, setBlockerAnswer,
    nextBlocker, prevBlocker, showBlockerAt,
    answerBlocker, answerBlockerAll, answerBlockerStaged, decideBlocker,
    approvalSending, approvalDeliveryError,
    answersFor, requestsForTrace,
    setSuppressed: (value) => { suppressed.value = !!value },
    onOpen: (handler) => { openHandler = handler },
  }
}

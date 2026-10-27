// The switcher's own helpers — ordering, naming, elapsed copy. The status
// VOCABULARY it renders is not defined here: it lives in sessionStatus.js, the
// single place every regin surface reads a session's label, dot and glyph
// from. This module only says which server phase maps onto it and how rows
// sort.
//
// The server publishes an eight-value phase (`_session_phase` in
// web/blueprints/trace/sessions.py) and both the /live card and this switcher
// render it without re-deriving. Eight states is a status *report*; the
// switcher needs a state you can read at a glance from an 8px dot in a rail,
// so they fold into the shared vocabulary's keys — is it moving, does it want
// me, has it gone quiet, is it over, has it not started.

import { parseLocalIso, serverAgeMs } from './sessionActivity.js'
import { statusFromPhase, statusMeta } from './sessionStatus.js'
import { formatter } from '../i18n/active.js'
import { fmtAge, fmtDuration, fmtDurationAgo } from './time.js'

export function stateOf(row) {
  return statusFromPhase(row?.phase)
}

export function stateMeta(row) {
  return statusMeta(stateOf(row))
}

// "Active now" means moving, wanting you, or alive at the prompt — not merely
// un-ended. `idle` belongs here and `inactive` does not, and the difference is
// who says so: `idle` is a runner regin owns reporting that the agent is
// sitting at the prompt, while `inactive` is only "silent past the stale
// window" — a session abandoned nine hours ago carries that same phase as one
// wedged a minute ago. Listing those as active drowns the ones that are.
export const ACTIVE_STATES = new Set(['working', 'retrying', 'idle', 'awaiting'])

// Getters, so a lookup reads the active locale at render time.
export const GROUP_LABEL = Object.freeze({
  get needs_you() { return formatter().t('sessions.session_switcher.group.needs_you') },
  get active() { return formatter().t('sessions.session_switcher.group.active') },
  get recent() { return formatter().t('sessions.session_switcher.group.recent') },
})

// R4: "needs you" is `awaiting` and nothing else. `retrying` is a run stalled
// on the network, not on a human, so it groups with the working — the same
// verdict Home reaches from the server's bucket.
export function groupOf(row) {
  const state = stateOf(row)
  if (state === 'awaiting') return 'needs_you'
  return ACTIVE_STATES.has(state) ? 'active' : 'recent'
}

// Mirrors `_SESSION_STATUS` in lib/palette/rows.py, so a fallback row is toned
// the way the server would have toned it.
function fallbackBucket(row) {
  const group = groupOf(row)
  if (group !== 'recent') return group
  return ['ended', 'closed'].includes(stateOf(row)) ? 'done' : 'quiet'
}

// The server's builder fills `row`, but it is best-effort per page — a failure
// there leaves `row: null` rather than failing the roster, so the list still
// needs a row of the same shape to render.
export function paletteRowOf(row) {
  if (row?.row) return row.row
  const id = row?.trace_id || ''
  const meta = stateMeta(row)
  return {
    kind: 'session',
    ref: `#${id.slice(0, ID_PREFIX_LEN)}`,
    title: row?.title || formatter().t('sessions.session_switcher.untitled'),
    status: { word: meta.label, bucket: fallbackBucket(row) },
    owners: [],
    context: lastLine(row),
  }
}

// `title` is nullable until the session names itself; the id prefix is what
// every other regin surface falls back to.
//
// The prefix is only ever a PREFIX. Slicing unconditionally is right for the
// 36-char uuid this usually is and wrong for anything shorter — a trace id of
// `manual-gate` came out as `manual-g`, which is not a truncation the reader
// can see, it is a different string that does not resolve.
const ID_PREFIX_LEN = 8

export function rowName(row) {
  if (row?.title) return row.title
  const id = row?.trace_id
  if (!id) return formatter().t('sessions.session_switcher.session')
  return id.length > ID_PREFIX_LEN ? `${id.slice(0, ID_PREFIX_LEN)}…` : id
}

// Two different questions, and which one applies depends on the state. A
// session that is moving answers "running for"; one that stopped answers "how
// long ago" — counting up from its start after it went quiet would report
// hours of work that never happened.
export function sessionElapsed(row, clock) {
  if (!row) return null
  const running = ACTIVE_STATES.has(stateOf(row))
  const ms = serverAgeMs(running ? (row.last_start_at || row.started_at) : row.last_seen, clock)
  return ms == null ? null : { ms: Math.max(0, ms), running }
}

export function sessionElapsedText(row, clock) {
  const e = sessionElapsed(row, clock)
  if (!e) return '—'
  return e.running ? fmtDuration(e.ms, 'coarse') : fmtDurationAgo(e.ms, 'coarse')
}

// The entity preview's compact age ("14m", "2h", "3d"). Session stamps are
// naive host-local, so they go through the server clock like the roster's do;
// read as UTC, every session in a UTC+N browser is hours in the future.
export function sessionAge(iso, clock) {
  return fmtAge(serverAgeMs(iso, clock), { style: 'compact' })
}

export function rosterMeta(row, clock) {
  const { t } = formatter()
  const parts = [t('sessions.session_switcher.turn', { n: row?.turn ?? 0 })]
  if (row?.context_pct != null) {
    parts.push(t('sessions.session_switcher.ctx', { pct: Math.round(row.context_pct) }))
  }
  parts.push(sessionElapsedText(row, clock))
  return parts.join(' · ')
}

export function tokensLabel(row) {
  const total = (row?.input_tokens || 0) + (row?.output_tokens || 0)
  if (!total) return '—'
  const { t } = formatter()
  if (total < 1000) return t('sessions.session_switcher.tokens', { n: total })
  return t('sessions.session_switcher.tokens_k', { n: Math.round(total / 1000) })
}

// The last span the session emitted — the row's "current activity" line.
export function lastLine(row) {
  const tail = row?.tail || []
  return tail.length ? tail[tail.length - 1].text : ''
}

// The order both surfaces render, and the order the 1–9 hotkeys count in — so
// the rail's number and the palette's number are always the same session.
//
// It mirrors the server's own ranking (`_PRIORITY` in
// web/blueprints/trace/switcher.py) — that table is ordered to fold onto THIS
// one, phase for state, so the two cannot pick different survivors at the
// roster's cap. Re-sorting by recency alone here would undo the server's rank
// at the last step: a session touched two seconds ago would outrank the one
// parked on a question, on the one surface whose job is to surface it.
const STATE_RANK = {
  awaiting: 0, retrying: 1, working: 2, idle: 3, starting: 4, inactive: 5,
  ended: 6, closed: 6,
}

export function orderRows(rows) {
  return [...(rows || [])].sort((a, b) => {
    const rank = STATE_RANK[stateOf(a)] - STATE_RANK[stateOf(b)]
    if (rank) return rank
    const at = parseLocalIso(a.last_seen)?.getTime() ?? 0
    const bt = parseLocalIso(b.last_seen)?.getTime() ?? 0
    return bt - at
  })
}

// 1–9 are hotkeys; a tenth row is still selectable, it just has no number.
export const MAX_HOTKEY = 9

export function hotkeyFor(index) {
  return index < MAX_HOTKEY ? String(index + 1) : ''
}

export function traceHref(row) {
  // The list route is /trace/sessions — a bare /sessions mounts nothing and
  // renders an empty pane.
  return `/trace/sessions/${row.trace_id}`
}

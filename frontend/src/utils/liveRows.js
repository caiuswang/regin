// Row semantics for the /live mobile session-tail card. Pure, stateless
// functions only (same contract as traceFormatters.js).
//
// One-map rule: label / detail / dot-color primitives are IMPORTED from
// traceFormatters.js — this module adds only the live-card projections that
// have no desktop equivalent: the signal/system tier split (v4/v5), the
// human row phrasing (v5), the message-vs-activity row kind (v6), and the
// filter-sheet category buckets.
import {
  terminalSpanDetail,
  toolDisplayName,
  isErrorToolSpan,
  isDeniedToolSpan,
  isRejectedToolSpan,
  memoryRecallOneLiner,
  scheduleWakeupParts,
  EDIT_TOOL_NAMES,
  categoryOf,
  SPAN_CATEGORIES,
  spanMatchesSearch,
} from './traceFormatters.js'
import { fmtDuration } from './time.js'
import { formatter } from '../i18n/active.js'
import { badgeTasks, countTasks } from './taskScope.js'

// The filter sheet renders the same 10 buckets as the desktop Terminal
// (definitions live in traceFormatters.js — no duplicated maps).
export const CATEGORIES = SPAN_CATEGORIES

// Resolved per call, never at module load, so a locale switch re-renders.
const tx = (...args) => formatter().t(...args)

// ── Row kind (v6 message-first hierarchy) ────────────────────

export function rowKind(span) {
  const n = span?.name || ''
  if (n === 'prompt' || n === 'assistant_response') return 'msg'
  if (isQaSpan(span)) return 'qa'
  // Workflow phase markers are structure, not a tappable row — the view
  // renders them as a centered divider band, not a LiveTailRow button.
  if (n === 'workflow.phase') return 'phase'
  return 'act'
}

// Centered phase-band label ("PHASE 3 · verify"). index is stamped 1-based
// at ingest (workflow_ingest._phase_spans enumerates from 1).
export function phaseBandLabel(span) {
  const a = span?.attributes || {}
  const n = a.index ?? 1
  return a.title
    ? tx('sessions.live_rows.phase_band_titled', { n, title: a.title })
    : tx('sessions.live_rows.phase_band', { n })
}

// Ask-user-question / permission spans get their own delicate 2-line row
// (v8) instead of the generic one-line activity row. `permission.denied`
// belongs here too: the pending permreq- placeholder is retired when the
// denial lands, so this span is the ONLY surviving record of the outcome —
// leaving it out meant a denial simply vanished from the card.
export function isQaSpan(span) {
  const n = span?.name || ''
  return n === 'tool.AskUserQuestion' || n === 'permission.request'
    || n === 'permission.denied'
    || (span?.span_id || '').startsWith('permreq-')
    || isHeldToolSpan(span)
}

// A gated call regin-permit holds for the web: its `pending-<tool_use_id>`
// tool row is the permission card, since a call allowed or denied from the
// web never raises a classic PermissionRequest of its own (F158 P0 Q3).
export function isHeldToolSpan(span) {
  return span?.status_code === 'PENDING' && !!span?.attributes?.mod_held
}

// Which of those spans is a QUESTION — answered with a pick, not allowed or
// denied. The name alone can't say: a parked gated call reaches the card as
// one `permission.request` (the serve-time merge collapses its `tool.`
// placeholder into it), so keying the answer surface on the name left those
// with no selectable options at all. `kind` is stamped only by the SDK tier;
// a hook-tier row carries none, and its questions are what identify it — the
// same rule as `agent_messages.blockers._prompt_fields`.
export function isAskSpan(span) {
  const name = span?.name || ''
  if (name === 'tool.AskUserQuestion') return true
  if (!isQaSpan(span)) return false
  const a = span?.attributes || {}
  if (a.kind === 'question') return true
  // A denial's outcome rides its span NAME, not its attributes (permRowModel
  // says so, and `_build_perm_attrs` never stamps `denied` on one). The hook
  // tier does stamp `questions` on a denied ask, so reading those as an open
  // question would render "answered" for an answer nobody gave.
  return name !== 'permission.denied' && (a.questions || []).length > 0
}

// Pure projection for the qa mini row: glyph + eyebrow, the question (or
// requested command), and the outcome line. Full detail lives in the sheet.
function askRowOutcome(a, chosen, pending) {
  if (a.denied) {
    const label = a.deny_kind === 'chat' ? tx('sessions.live_rows.answered_in_chat') : tx('sessions.live_rows.denied')
    return { mark: '✗', answer: label }
  }
  if (chosen) return { mark: '✓', answer: chosen }
  // An ask that ended with no pick is NOT "answered" — it was declined (the
  // session was torn down under it, say). Claiming otherwise credits the
  // operator with an answer they never gave.
  if (!pending && a.error) return { mark: '✗', answer: a.error }
  return { mark: '…', answer: pending ? tx('sessions.live_rows.waiting_answer') : tx('sessions.live_rows.answered') }
}

function askRowModel(a, pending) {
  const qs = a.questions || []
  const q = qs[0] || {}
  const ans = a.denied ? '' : (a.answers || {})[q.question]
  const chosen = Array.isArray(ans) ? ans.join(', ') : (ans || '')
  return {
    glyph: '?',
    eyebrow: [tx('sessions.live_rows.ask_user'),
      q.multiSelect ? tx('sessions.live_rows.multi_select') : tx('sessions.live_rows.single_select'),
      qs.length > 1 ? tx('sessions.live_rows.more_questions', { n: qs.length - 1 }) : ''].filter(Boolean).join(' · '),
    badge: a.denied ? (a.deny_kind === 'chat' ? tx('sessions.live_rows.chat_instead') : tx('sessions.live_rows.denied')) : '',
    denied: !!a.denied,
    main: q.question || tx('sessions.live_rows.question_fallback'),
    mono: false,
    ...askRowOutcome(a, chosen, pending),
  }
}

function permOutcome(denied, pending, a) {
  if (denied) return { mark: '✗', answer: a.reason || tx('sessions.live_rows.denied') }
  if (pending) return { mark: '…', answer: tx('sessions.live_rows.waiting_permission') }
  return { mark: '✓', answer: tx('sessions.live_rows.granted') }
}

function permMain(a, tool) {
  if (a.command_preview) return { main: `$ ${a.command_preview}`, mono: true }
  if (a.requested_permission) return { main: a.requested_permission, mono: true }
  const q = a.questions?.[0]?.question
  return q ? { main: q, mono: false } : { main: `tool.${tool}`, mono: true }
}

function permRowModel(span, a, pending) {
  // The backend never writes decision fields onto permission.request — the
  // denial arrives as a separate permission.denied span (permission_events
  // `handle_denied`), so the span NAME is the authoritative denied signal.
  const denied = span?.name === 'permission.denied'
    || a.decision === 'denied' || !!a.denied
  const tool = toolDisplayName(a.tool_name || 'tool')
  return {
    glyph: '⚠',
    eyebrow: tx('sessions.live_rows.permission_eyebrow', { tool }),
    badge: denied ? tx('sessions.live_rows.denied') : '',
    denied,
    ...permMain(a, tool),
    ...permOutcome(denied, pending, a),
  }
}

export function qaRowModel(span) {
  const a = span?.attributes || {}
  const pending = span?.status_code === 'PENDING'
  return isAskSpan(span)
    ? askRowModel(a, pending)
    : permRowModel(span, a, pending)
}

// ── In-flight run state ──────────────────────────────────────
//
// A span the agent has not finished. `status_code === 'PENDING'` is the whole
// signal — the merge keeps a placeholder row only while its resolved span is
// absent, so a PENDING row that reached the reader IS still open.
//
// Two outcomes, not one, because they ask opposite things of the reader. The
// split follows the attention ramp the session switcher already states
// (sessionSwitcher.js STATES): amber is the one state allowed to demand
// action, emerald means moving on its own. A parked question or permission
// request is blocked ON THE USER; a running tool is not.
// `queued` is the serve-time merge's verdict on a runner placeholder with no
// hook twin yet (lib/trace/merge.py `_mark_queued_sdk_placeholders`): the
// model asked for the call, the harness has not started it. It is not in
// flight, so nothing that means "running" — the promotion to a full card,
// the Focus keep-set, a turn's liveness — may read it as such.
export function runStateOf(span) {
  if (span?.status_code !== 'PENDING') return ''
  if (span.status_message === 'queued') return 'queued'
  return isQaSpan(span) ? 'waiting' : 'running'
}

// The states that mean a turn is still open: the agent is doing something,
// is blocked on the reader, or has a call waiting its turn behind one. A
// queued call counts — the batch it belongs to is what is in flight, and the
// reader sees the whole batch, as the terminal shows it.
export function isLiveRunState(state) {
  return !!state
}

// Signal spans that keep a full-saturation dot (edits, failures, denials);
// everything else renders its category color as 55%-opacity texture (v7).
export function isHotSpan(span) {
  return EDIT_TOOL_NAMES.has(span?.name)
    || isErrorToolSpan(span)
    || isDeniedToolSpan(span)
}

// ── Signal filter (v4/v5): system spans hide by default ──────

const SIGNAL_EXACT = new Set([
  'prompt', 'assistant_response', 'subagent.start', 'subagent.stop',
  'file.edit', 'plan.edit', 'memory.recall', 'permission.request',
  'permission.denied', 'workflow.phase',
])

export function isSignal(span) {
  const n = span?.name || ''
  const a = span?.attributes || {}
  // Failures / denials / rejections never hide (shared helpers, as isHotSpan).
  if (isErrorToolSpan(span) || isDeniedToolSpan(span)) return true
  if (SIGNAL_EXACT.has(n)) return true
  if (n === 'rule.check') return (a.findings || 0) > 0
  if (n.startsWith('pre_tool.')) return false
  if (n.startsWith('tool.') || n.startsWith('skill.')) return true
  return false // unknown ⇒ system: new span types never flood the card
}

// ── Human row phrasing (v5): what happened, not the span type ─

const TOOL_VERB = {
  Read: 'read', Edit: 'edited', Write: 'wrote', MultiEdit: 'edited',
  NotebookEdit: 'edited', apply_patch: 'edited', Grep: 'searched',
  WebFetch: 'fetched', WebSearch: 'searched_web',
}

// Plain-text projection of markdown-ish text: links keep their text, list
// markers and syntax marks drop, whitespace collapses. Used by message
// rows and the NOW zone's 2-line clamp. Underscore/tilde emphasis is only
// stripped when PAIRED — snake_case identifiers (file_path, tool_use_id …)
// are everyday content here and must survive. `\b_…_\b` is safe for them
// because `_` is a word character: no boundary exists inside snake_case.
export function stripMarkdown(text) {
  return (text || '')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1')   // [text](url) → text
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, '') // leading list markers
    .replace(/(\*\*|__|~~)([^\n]*?)\1/g, '$2') // paired bold / strike
    .replace(/\b_([^_\n]+)_\b/g, '$1')         // paired italic underscores
    // Paired single-asterisk italic; inner edges must be non-space so
    // arithmetic ("3 * 4") and globs ("*.py and *.md") survive intact.
    .replace(/\*(\S(?:[^*\n]*\S)?)\*/g, '$1')
    .replace(/^```.*$/gm, '')                  // fence lines
    .replace(/`([^`\n]+)`/g, '$1')             // inline code, unwrapped
    .replace(/^#{1,6}\s+/gm, '')               // heading markers
    .replace(/^>\s?/gm, '')                    // blockquote markers
    // No blanket [#*`>] strip: literal `*`/`>`/`#` in prose ("3 * 4",
    // "a > b", "*.py", "C#") are content, not syntax.
    .replace(/\s+/g, ' ')
    .trim()
}

function humanToolMain(span, a) {
  // `tool.failure` is a literal span name — the failed tool's identity
  // rides attributes.tool_name (post_tool_failure), same as desktop's
  // fullLabel/spanLabel special-case.
  const t = toolDisplayName(span.name === 'tool.failure'
    ? (a.tool_name || 'tool') : span.name.slice(5))
  const outcome = toolOutcomeMain(span, a, t)
  if (outcome) return outcome
  if (t === 'Bash') {
    return { pre: '$', text: a.command_preview || a.description || tx('sessions.live_rows.shell'), mono: true }
  }
  const verb = toolVerbMain(t, a)
  if (verb) return verb
  const det = terminalSpanDetail(span)
  return { text: t + (det ? ` · ${det}` : '') }
}

function toolVerbMain(t, a) {
  const file = a.file_path ? a.file_path.split('/').pop() : ''
  if (!TOOL_VERB[t] || !(file || a.pattern || a.query || a.url)) return null
  const what = a.pattern
    ? (file ? tx('sessions.live_rows.pattern_in_file', { pattern: a.pattern, file }) : a.pattern)
    : (file || a.query || a.url)
  return { text: tx(`sessions.live_rows.verb.${TOOL_VERB[t]}`, { what }) }
}

// Sentence-case a shared one-liner ("recalled 2 memories" → "Recalled …").
function capitalize(text) {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text
}

// Failed / rejected / denied tool rows must SAY so — the success verb
// ("Wrote config.py" for a blocked write) or a bare command line with only
// an amber dot is a color-only cue that reads as success.
function toolOutcomeMain(span, a, t) {
  const what = a.command_preview || (a.file_path ? a.file_path.split('/').pop() : '')
  // A command preview keeps the code font even on the failure path — that's
  // exactly where the literal command matters most.
  const mono = !!a.command_preview
  // A stuck/aborted tool is served as status ERROR with `is_interrupt` (merge
  // demotion for lost ingest, or the user-interrupt capture). It keeps its
  // original tool name, so the interrupt marker — not the tool's success verb
  // — must lead the row. `interrupt_source: 'user'` distinguishes a human abort.
  if (a.is_interrupt) {
    const head = tx(a.interrupt_source === 'user'
      ? 'sessions.live_rows.interrupted_by_user' : 'sessions.live_rows.interrupted', { tool: t })
    return { pre: '⏹', text: `${head}${what ? ` · ${what}` : ''}`, mono }
  }
  if (span.name === 'tool.failure') {
    return { pre: '✗', text: `${tx('sessions.live_rows.failed', { tool: t })}${what ? ` · ${what}` : ''}`, mono }
  }
  // Same predicates that drive the hot-dot/signal tiering — the outcome
  // text and the tier must never disagree about rejected/denied.
  if (isRejectedToolSpan(span)) {
    return {
      pre: '✗',
      text: a.reject_reason
        ? tx('sessions.live_rows.blocked_reason', { tool: t, reason: a.reject_reason })
        : tx('sessions.live_rows.blocked', { tool: t }),
    }
  }
  if (isDeniedToolSpan(span)) {
    const head = tx(a.deny_kind === 'chat'
      ? 'sessions.live_rows.tool_denied_chat' : 'sessions.live_rows.tool_denied', { tool: t })
    return { pre: '✗', text: `${head}${what ? ` · ${what}` : ''}`, mono }
  }
  return null
}

// Task-event row phrasing: checklist glyph replaces the dot, subject as the
// line (prefixed "started · " while in progress), struck when completed.
function taskEventMain(a) {
  const st = a.status
  let glyph = '☐'
  let taskCls = ''
  if (st === 'in_progress') { glyph = '◔'; taskCls = 'doing' }
  else if (st === 'completed') { glyph = '☑'; taskCls = 'done' }
  const subject = a.subject || ''
  return {
    text: st === 'in_progress' ? tx('sessions.live_rows.task_started', { subject }) : subject,
    dim: true,
    taskGlyph: glyph,
    taskCls,
    struck: st === 'completed',
  }
}

// Exact-name phrasing builders (same idiom as traceFormatters'
// _TERMINAL_DETAIL_BUILDERS — keyed dispatch instead of a branch ladder).
// Every signal-tier span name needs a human phrasing here or below —
// raw span-type names must never reach the default view (acceptance 8c).
const MAIN_BUILDERS = {
  prompt: a => ({ pre: tx('sessions.live_rows.you'), text: stripMarkdown(a.text) }),
  assistant_response: a => ({ text: stripMarkdown(a.text) }),
  'assistant.thinking': a => ({ pre: tx('sessions.live_rows.thinking'), text: stripMarkdown(a.thinking_text), dim: true }),
  'subagent.start': a => ({
    text: tx('sessions.live_rows.agent_started', { name: a.label || a.agent_type || (a.agent_id || '').slice(0, 8) }),
  }),
  // Agent launch/done + task events are the four differentiated row kinds
  // : violet agent affordance, quiet checklist glyphs. `agent` tints the
  // dot/pre violet; `taskGlyph`/`struck` swap the dot for a checklist mark.
  'tool.Agent': a => ({
    pre: tx('sessions.live_rows.agent_pre', { type: a.subagent_type || a.agent_type || tx('sessions.live_rows.agent_fallback') }),
    text: a.description ? `— ${a.description}` : '',
    agent: true,
  }),
  'subagent.stop': a => ({
    pre: tx('sessions.live_rows.agent_finished', { name: a.label || a.agent_type || tx('sessions.live_rows.agent_fallback') }),
    text: a.result_preview || '',
    agent: true,
    agentDone: true,
  }),
  'tool.TaskCreate': a => taskEventMain(a),
  'tool.TaskUpdate': a => taskEventMain(a),
  // ScheduleWakeup is turn-final: `stop` = agent finished (mirror the
  // subagent.stop "◆ finished" idiom); otherwise the agent paused to resume
  // later, with `reason` explaining why (often background polling).
  'tool.ScheduleWakeup': a => {
    const p = scheduleWakeupParts(a)
    return p.finished
      ? { pre: tx('sessions.live_rows.wakeup_finished'), text: tx('sessions.live_rows.loop_stopped'), agent: true, agentDone: true, dim: true }
      : { pre: '⏸', text: capitalize(p.main), dim: true }
  },
  'rule.check': a => ({
    text: a.findings
      ? tx('sessions.live_rows.rule_findings', { id: a.rule_id || '', n: a.findings }, a.findings > 1 ? 2 : 1)
      : tx('sessions.live_rows.rule_clean', { id: a.rule_id || '' }),
    dim: !a.findings,
  }),
  'file.edit': a => ({
    text: a.file_path ? tx('sessions.live_rows.verb.edited', { what: a.file_path.split('/').pop() }) : tx('sessions.live_rows.edited_file'),
  }),
  'plan.edit': a => ({
    text: a.file_path ? tx('sessions.live_rows.plan_updated_file', { file: a.file_path.split('/').pop() }) : tx('sessions.live_rows.plan_updated'),
  }),
  'memory.recall': (_a, span) => ({ text: capitalize(memoryRecallOneLiner(span)) }),
}

// The row's one line of human language: `{ pre?, text, mono?, dim? }`.
// `pre` renders bold ("You", "$"), `mono` switches to the code font,
// `dim` mutes low-signal rows. The dot color carries the category.
export function humanMain(span) {
  const a = span.attributes || {}
  const n = span.name || ''
  if (Object.hasOwn(MAIN_BUILDERS, n)) return MAIN_BUILDERS[n](a, span)
  if (n.startsWith('skill.')) return { text: tx('sessions.live_rows.skill', { name: a.skill_id || a.skill_name || '' }) }
  if (n.startsWith('tool.')) return humanToolMain(span, a)
  // System rows (visible only via the show-system toggle) keep the raw name.
  const det = terminalSpanDetail(span)
  return { text: n + (det ? ` · ${det}` : ''), dim: true }
}

// ── Filter predicate + per-category counts ───────────────────

export function countByCategory(spans) {
  const counts = { all: 0 }
  for (const c of CATEGORIES) counts[c.id] = 0
  for (const s of spans || []) {
    counts.all += 1
    counts[categoryOf(s)] += 1
  }
  return counts
}

// The card's visible-row predicate: signal tier, category chip, search
// (same haystack the desktop Terminal searches — shared spanMatchesSearch).
export function filterSpans(spans, { showSystem, category, query }) {
  const q = (query || '').trim().toLowerCase()
  return (spans || []).filter(s => {
    if (!showSystem && !isSignal(s)) return false
    if (category && category !== 'all' && categoryOf(s) !== category) return false
    return spanMatchesSearch(s, q)
  })
}

// Copy payload for an activity row's sheet: the most useful attr, falling
// back to the span's attrs JSON (spec v7.1).
export function activityCopyPayload(span) {
  const a = span.attributes || {}
  return a.command_preview || a.text || a.file_path
    || JSON.stringify({ name: span.name, span_id: span.span_id, attributes: a }, null, 2)
}

// Reverse find without Array.prototype.findLast (older build targets).
export function findLastSpan(spans, predicate) {
  for (let i = (spans || []).length - 1; i >= 0; i--) {
    if (predicate(spans[i])) return spans[i]
  }
  return null
}

// ── Per-agent span scoping ───────────────────────────────────
// A span is agent-internal iff attributes.agent_id is set. The three marker
// names are the compact representation of each subagent in the MAIN timeline
// (they also carry agent_id, but belong to main's view, never a scope).
export const SCOPE_MARKERS = new Set(['tool.Agent', 'subagent.start', 'subagent.stop'])

// scopeId null → main scope: spans WITHOUT agent_id, plus the markers.
// scopeId set → that agent's spans only (agent_id === scopeId), markers out.
export function inScope(span, scopeId) {
  const aid = span?.attributes?.agent_id
  if (scopeId) return aid === scopeId && !SCOPE_MARKERS.has(span?.name)
  return !aid || SCOPE_MARKERS.has(span?.name)
}

export function partitionScope(spans, scopeId) {
  return (spans || []).filter(s => inScope(s, scopeId))
}

// One status phrasing for every scoped-agent surface (scope bar, scoped NOW
// zone, the agents sheet's status column). Server statuses beyond the plain
// running/finished pair:
//   waiting     — alive but blocked on a human (pending ask/permission);
//   interrupted — the launch was denied/killed (tooldeny ERROR marker), so a
//                 subagent.stop will never come;
//   stale       — no deny marker, but the agent went silent (killed
//                 terminal etc. — real activity always advances last_seen).
// `compact` shortens for narrow slots (the agents sheet's time column at
// 375px — the full phrase squeezes the description to ~10ch); the scope
// bar / NOW zone keep the verbose form.
export function agentStatusLabel(agent, elapsed, { compact = false } = {}) {
  if (agent.status === 'interrupted') return tx('sessions.live_rows.status.interrupted')
  if (agent.status === 'waiting') return compact ? tx('sessions.live_rows.status.waiting') : tx('sessions.live_rows.status.waiting_input')
  if (agent.status === 'stale') {
    return tx(compact ? 'sessions.live_rows.status.stale' : 'sessions.live_rows.status.stale_last_seen',
      { clock: agent.lastSeenClock })
  }
  if (agent.running) return tx('sessions.live_rows.status.running', { elapsed })
  // Real subagent.stop markers are point events (duration_ms 0); the
  // duration derives from segment span times and can still be unknown —
  // never render a dangling "finished · ".
  const dur = fmtDuration(agent.durationMs)
  return dur ? tx('sessions.live_rows.status.finished_dur', { dur }) : tx('sessions.live_rows.status.finished')
}

// done/total across the session's FINAL task snapshot (meta.task_list.final),
// never re-derived from the loaded tail. Scoped to the agent whose list the
// badge speaks for (see taskScope.js). Null when the session used no tasks.
export function taskSummaryOf(finalTasks) {
  const tasks = badgeTasks(finalTasks)
  return tasks.length ? countTasks(tasks) : null
}

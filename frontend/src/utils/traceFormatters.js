import { readableCodexText } from './collaborationMessage.js'
import { plainText, searchText } from './plainText.js'
// Pure formatters extracted from SessionConversationView (PR 2.3a). All
// functions in this module are stateless: given the same input they
// produce the same output, with no closure over component state or
// reactive dependencies. SFCs that need them should import from here
// rather than re-declaring locally. Ages, durations and dates are
// utils/time.js's, which renders them in the UI locale.

// ── Time / number / text ─────────────────────────────────────

// Backend span/session timestamps are NAIVE local ISO strings with 6-digit
// microseconds; bare `new Date(iso)` on those is engine-dependent (WebKit
// rejects the long fraction). Every wall-clock formatter parses through
// parseLocalIso, which handles both naive and explicitly-zoned inputs.
import { parseLocalIso } from './sessionActivity.js'
import { fmtElapsedSeconds } from './time.js'
import { formatter } from '../i18n/active.js'

// Every label below renders through the active locale at call time.
const ft = (...args) => formatter().t(...args)

export function fmtTime(iso) {
  const d = parseLocalIso(iso)
  if (!d || Number.isNaN(d.getTime())) return '--:--:--'
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  return `${hh}:${mm}`
}

export function fmtClock(iso) {
  const d = parseLocalIso(iso)
  if (!d || Number.isNaN(d.getTime())) return '--:--:--'
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  const ss = String(d.getSeconds()).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}

export function fmtTokens(n) {
  if (n == null) return ''
  if (n >= 1_000_000) return (n / 1_000_000).toFixed(1).replace(/\.0$/, '') + 'M'
  if (n >= 1_000) return (n / 1_000).toFixed(1).replace(/\.0$/, '') + 'k'
  return String(n)
}

// Shorten a full model id to a scannable family + version label:
//   claude-opus-4-8[1m] -> opus 4.8   ·   claude-haiku-4-5 -> haiku 4.5
// The `[1m]`-style context-window suffix is dropped from the chip (keep
// the full id in a title tooltip at the call site). Falls back to a
// `claude-` / `[...]`-stripped form for any shape we don't recognise.
export function fmtModel(model) {
  if (!model) return ''
  const m = String(model).match(/(opus|sonnet|haiku)-(\d+)-(\d+)/i)
  if (m) return `${m[1].toLowerCase()} ${m[2]}.${m[3]}`
  return String(model).replace(/^claude-/, '').replace(/\[.*\]$/, '')
}

// USD cost. Sub-cent values keep 4 dp (per-tool costs are often fractions
// of a cent); anything larger rounds to 2 dp. Empty string for null.
export function fmtCost(usd) {
  if (usd == null) return ''
  if (usd < 0.01) return '$' + usd.toFixed(4)
  return '$' + usd.toFixed(2)
}

export function fmtBytes(n) {
  if (!n) return ''
  if (n >= 1024 * 1024) return (n / (1024 * 1024)).toFixed(1).replace(/\.0$/, '') + ' MB'
  if (n >= 1024) return (n / 1024).toFixed(1).replace(/\.0$/, '') + ' KB'
  return `${n} B`
}

export function truncate(text, max) {
  if (!text) return ''
  if (text.length <= max) return text
  return text.slice(0, max) + '…'
}

// Kimi trace ids are literally `session_<uuid>`, so a raw 8-char slice renders
// the constant "session_" for every Kimi row. Drop the provider prefix first so
// the short id stays a discriminator across providers.
export function shortTraceId(id, len = 8) {
  const raw = typeof id === 'string' ? id : ''
  const body = raw.startsWith('session_') ? raw.slice('session_'.length) : raw
  return body.slice(0, len)
}

// ── Tool / span semantics ────────────────────────────────────

export function toolDisplayName(tool) {
  // MCP tools come as `mcp__server__tool` — show just the tool segment,
  // the server is usually obvious from context and eats row width.
  if (tool && tool.startsWith('mcp__')) {
    const parts = tool.split('__')
    return parts[parts.length - 1] || tool
  }
  return tool
}

// Split an MCP tool name into its server + endpoint. Accepts the bare
// `mcp__server__endpoint` form or a span name with a leading `tool.`.
// The server is a single `__`-delimited segment; the endpoint keeps any
// remaining segments joined (a tool segment could itself contain `__`).
export function mcpParts(toolName) {
  if (!toolName) return null
  const raw = toolName.startsWith('tool.') ? toolName.slice(5) : toolName
  if (!raw.startsWith('mcp__')) return null
  const parts = raw.split('__')
  if (parts.length < 3) return null
  return { server: parts[1], endpoint: parts.slice(2).join('__') }
}

// Compact a noisy MCP server id for display. Plugin-provided servers come
// through as `plugin_<plugin>_<server>` and frequently repeat the name
// (`plugin_playwright_playwright`), which blows out chip/row width. Strip
// the `plugin_` prefix and collapse adjacent duplicate segments so that
// `plugin_playwright_playwright` → `playwright`; `gitnexus` is untouched.
function mcpServerDisplay(server) {
  if (!server) return server
  const segs = server.replace(/^plugin_/, '').split('_')
  const out = []
  for (const seg of segs) {
    if (out[out.length - 1] !== seg) out.push(seg)
  }
  return out.join('_')
}

// Row/chip label for any tool. MCP tools render as `server · endpoint`
// so the reader can tell which MCP server was hit; everything else falls
// back to the plain (server-stripped) tool name.
export function toolDisplayLabel(toolName) {
  const p = mcpParts(toolName)
  return p ? `${mcpServerDisplay(p.server)} · ${p.endpoint}` : toolDisplayName(toolName)
}

export function toolFilePath(span) {
  const a = span?.attributes || {}
  if (a.file_path) return a.file_path
  const ti = a.tool_input
  if (ti?.file_path) return ti.file_path
  if (ti?.path) return ti.path
  if (ti?.notebook_path) return ti.notebook_path
  const preview = ti?.preview
  if (typeof preview !== 'string' || !preview) return null
  try {
    const parsed = JSON.parse(preview)
    return parsed?.file_path || parsed?.path || parsed?.notebook_path || null
  } catch {
    const m = preview.match(/"(?:file_path|path|notebook_path)"\s*:\s*"([^"\\]*(?:\\.[^"\\]*)*)"/)
    if (!m) return null
    try {
      return JSON.parse(`"${m[1]}"`)
    } catch {
      return m[1]
    }
  }
}

// One-liner fallback when the rule.check span is rendered through a
// generic label slot (search index, ToC preview). The dedicated row
// template renders status / file / counts as separate spans so they can
// be colour-coded; this string is only used when that custom branch
// can't kick in.
export function ruleCheckOneLiner(span) {
  const a = span.attributes || {}
  const file = a.relative_path ? a.relative_path.split('/').pop() : ft('sessions.trace_formatters.rule_check')
  if (a.status === 'no_applicable_rules') return ft('sessions.trace_formatters.rule_no_applicable', { file })
  const total = a.applicable_rule_count ?? 0
  const violations = a.violating_rule_count ?? 0
  if (violations > 0) return ft('sessions.trace_formatters.rule_violated', { file, violations, total })
  return ft('sessions.trace_formatters.rule_passed', { file, total })
}

// One-liner for a `memory.recall` span: how many memories were injected
// into the prompt as `<recalled_experience>`. The full block + per-hit
// list render in the dedicated MemoryRecallRow card and the span detail
// panel. Delegated (like ruleCheckOneLiner) so the fullLabel/spanLabel
// twins don't grow another inline branch.
export function memoryRecallOneLiner(span) {
  const a = span.attributes || {}
  const n = a.hit_count ?? (a.hits ? a.hits.length : 0)
  // A `memory.recall` span marked source='skill_experience' is the
  // <skill_experience> block injected for an invoked skill, not generic recall.
  if (a.source === 'skill_experience') {
    return a.skill_id
      ? ft('sessions.trace_formatters.skill_experience_id', { skill: a.skill_id, n }, n)
      : ft('sessions.trace_formatters.skill_experience', { n }, n)
  }
  return ft('sessions.trace_formatters.recalled', { n }, n)
}

// A `tool.ScheduleWakeup` call is always turn-final: the agent yields control
// at the end of an autonomous (/loop) turn. `stop` ends the loop — the agent is
// finished; otherwise it schedules a resume after `delay_seconds`, with `reason`
// explaining why (often polling background work), so the row reads "paused", not
// "finished". Shared by fullLabel/toolLabel (conversation) and liveRows
// (live card) so the three surfaces can't drift. Returns
// `{ finished: boolean, main: string }`.
export function scheduleWakeupParts(a) {
  a = a || {}
  if (a.stop === true || a.stop === 'true') {
    return { finished: true, main: ft('sessions.trace_formatters.wakeup_finished') }
  }
  const resume = typeof a.resume_action === 'string' ? a.resume_action.trim() : ''
  // Idle poll-loop: a run of wakeups that each just reschedule (wakeup_links
  // stamps poll_round/poll_total). Collapse to a "waiting… (k/N)" progression;
  // the run's LAST member (round === total) exited into real work, so name it.
  if (a.poll_total > 1) {
    const total = a.poll_total
    const waiting = ft('sessions.trace_formatters.wakeup_waiting', { round: a.poll_round, total })
    const main = a.poll_round === total && resume
      ? ft('sessions.trace_formatters.wakeup_resumed', { main: waiting, resume })
      : waiting
    return { finished: false, poll: true, main }
  }
  const delay = Number(a.delay_seconds)
  const when = Number.isFinite(delay) && delay > 0 ? fmtElapsedSeconds(delay) : ''
  const reason = typeof a.reason === 'string' ? a.reason.trim() : ''
  let main = ft('sessions.trace_formatters.wakeup_scheduled')
  if (when && reason) main = ft('sessions.trace_formatters.wakeup_paused_when_reason', { when, reason })
  else if (when) main = ft('sessions.trace_formatters.wakeup_paused_when', { when })
  else if (reason) main = ft('sessions.trace_formatters.wakeup_paused_reason', { reason })
  if (resume) main = ft('sessions.trace_formatters.wakeup_resumed', { main, resume })
  return { finished: false, main }
}

// The retry banner claude drew, rebuilt from the span. The attempt counter is
// the load-bearing half — an operator reading a nine-minute turn needs to know
// it is on attempt 7, not merely that something errored once.
export function apiRetryLabel(a) {
  const label = a.label || ft('sessions.trace_formatters.api_error')
  const attempt = Number(a.attempt)
  const max = Number(a.max_attempts)
  const wait = a.retry_in ? '_wait' : ''
  // `retrying once` — claude's last attempt, which names no number. Saying
  // "final attempt" is what the screen said; inventing `attempt 10/10` here
  // would be reporting a count nothing ever counted.
  if (!Number.isFinite(attempt)) {
    if (!a.final) return label
    return wait
      ? ft('sessions.trace_formatters.retry_final_wait', { label, in: a.retry_in })
      : ft('sessions.trace_formatters.retry_final', { label })
  }
  const of = Number.isFinite(max) ? `/${max}` : ''
  return wait
    ? ft('sessions.trace_formatters.retry_attempt_wait', { label, attempt: `${attempt}${of}`, in: a.retry_in })
    : ft('sessions.trace_formatters.retry_attempt', { label, attempt: `${attempt}${of}` })
}

// ── Resumed-agent segments ────────────────────────────────────
// A `SendMessage` continuation emits a SECOND `subagent.start` under the same
// `agent_id` (lib/trace/projection `_reparent_subagents`), so one agent owns a
// card per run — while every per-agent source is keyed on the agent alone.
// `agent_segment_index`/`_count` (stamped by `_stamp_agent_segments`) are what
// tell the cards apart. Null for a single-segment agent: nothing to tell apart.
export function subagentSegment(attributes) {
  const { agent_segment_index: index, agent_segment_count: count } = attributes || {}
  if (index == null || !(count > 1)) return null
  return { index, count, isLatest: index === count - 1, isContinuation: index > 0 }
}

// An earlier run of a resumed agent. Nothing that describes the agent as a
// whole — the roster entry, the `tool.Agent` launch, which stays PENDING for
// the length of a foreground call — speaks for a run that has already stopped.
export function isSupersededSegment(attributes) {
  const segment = subagentSegment(attributes)
  return !!segment && !segment.isLatest
}

// The roster describes an agent's NEWEST run only, so an earlier segment that
// read it would claim to still be running work it already finished.
export function agentRosterEntryFor(attributes, agentById) {
  if (isSupersededSegment(attributes)) return null
  return agentById.get(attributes?.agent_id) || null
}

// NOTE: `fullLabel` (conversation view) and `spanLabel` (timeline/tree view,
// below) are drifted twins — both turn a span into a one-line label but cover
// different span families (fullLabel: task.notification / assistant_response /
// AskUserQuestion / reject_reason; spanLabel: plan.* / compact.* /
// workflow.phase / subagent.* / harness.local_command). Unifying them is the
// follow-up the module header flags; until then, edit both when the shared
// branches (tool.* / rule.check) change.
export function fullLabel(span) {
  const a = span.attributes || {}
  const name = span.name || ''
  if (name === 'prompt') return plainText(a.text) || ft('sessions.trace_formatters.prompt')
  if (name === 'task.notification') return plainText(a.summary) || ft('sessions.trace_formatters.background_task')
  if (name === 'assistant_response') return plainText(a.text) || ft('sessions.trace_formatters.response')
  if (name === 'harness.recap') return plainText(a.content) || ft('sessions.trace_formatters.recap')
  if (name === 'harness.api_retry') return apiRetryLabel(a)
  if (name === 'harness.api_error') return plainText(a.label) || ft('sessions.trace_formatters.api_error')
  if (a.codex_cell_id) return ft('sessions.trace_formatters.codex_cell', { id: a.codex_cell_id })
  if (name === 'tool.failure') {
    const tool = toolDisplayLabel(a.tool_name || 'tool')
    const bits = [ft('sessions.trace_formatters.failed_tool', { tool })]
    if (a.is_interrupt) bits.push(ft('sessions.trace_formatters.user_interrupt'))
    if (a.error) bits.push(`— ${a.error}`)
    return bits.join(' ')
  }
  if (name.startsWith('tool.')) {
    const tool = toolDisplayLabel(name.slice(5))
    const fp = toolFilePath(span)
    const fileTail = fp ? fp.split('/').pop() : null
    if (a.reject_reason) {
      return fileTail
        ? `${tool}: ${fileTail} — ${a.reject_reason}`
        : `${tool}: ${a.reject_reason}`
    }
    if (a.command_preview) return `${tool}: ${a.command_preview}`
    const agentLaunch = name === 'tool.Agent' && agentLaunchLabel(a, tool)
    if (agentLaunch) return agentLaunch
    if (name === 'tool.TaskCreate' && a.subject) {
      return a.task_id ? `${tool} #${a.task_id}: ${a.subject}` : `${tool}: ${a.subject}`
    }
    if (name === 'tool.TaskUpdate' && a.task_id) {
      return a.status ? `${tool} #${a.task_id} → ${a.status}` : `${tool} #${a.task_id}`
    }
    if (name === 'tool.TaskOutput' && a.task_id) {
      return a.status ? `${tool} #${a.task_id} → ${a.status}` : `${tool} #${a.task_id}`
    }
    if (name === 'tool.ScheduleWakeup') {
      return `${tool}: ${scheduleWakeupParts(a).main}`
    }
    if (name === 'tool.Skill' && a.skill_name) {
      return `${tool}: ${a.skill_name}`
    }
    if (a.questions && a.questions.length) {
      const answers = a.answers || {}
      const joined = a.questions.map(q => {
        const text = q?.question || q?.header || ''
        const ans = answers[q?.question]
        return ans ? `${text} → ${ans}` : text
      }).join('\n')
      return `${tool}:\n${joined}`
    }
    // ToolSearch: prefer `loaded_tools` (authoritative tools the search
    // returned) over `selected_tools` (parsed from the `select:` query).
    // For keyword queries `loaded_tools` is the only place names appear.
    const tsTools = a.loaded_tools && a.loaded_tools.length
      ? a.loaded_tools
      : a.selected_tools
    if (tsTools && tsTools.length) {
      const short = tsTools.map(t => t.split('__').pop()).join(', ')
      return `${tool}: ${short}`
    }
    if (a.query) return `${tool}: ${a.query}`
    if (a.url) return `${tool}: ${a.url}`
    if (a.pattern && fp) return `${tool}: ${ft('sessions.trace_formatters.pattern_in', { pattern: a.pattern, file: fp.split('/').pop() })}`
    if (a.pattern) return `${tool}: ${a.pattern}`
    if (fp) return `${tool}: ${fp.split('/').pop()}`
    return tool
  }
  switch (name) {
    case 'skill.read': return ft('sessions.trace_formatters.skill_read', { id: a.skill_id || '' })
    case 'skill.invoke': return ft('sessions.trace_formatters.skill_invoke', { id: a.skill_id || '' })
    case 'file.edit': return ft('sessions.trace_formatters.file_edit', { file: a.file_path ? a.file_path.split('/').pop() : '' })
    case 'plan.edit': return ft('sessions.trace_formatters.plan_edit', { file: a.file_path ? a.file_path.split('/').pop() : '' })
    case 'rule.check': return ruleCheckOneLiner(span)
    case 'memory.recall': return memoryRecallOneLiner(span)
    case 'subagent.start': return ft('sessions.trace_formatters.subagent', { tag: a.agent_type || '' })
    case 'subagent.stop': return ft('sessions.trace_formatters.subagent_done')
  }
  return name
}

// Subagent identity tag: the explicit agent_type, else a short agent_id.
function subagentTag(a) {
  return a.agent_type || (a.agent_id ? a.agent_id.slice(0, 8) : '')
}

// One-line goal for a `tool.Agent` launch row: the launch `description` is
// the run's purpose. Most launches are folded into their subagent row
// (useAgentLaunchMerge); this covers the unpaired ones — chiefly the PENDING
// twin emitted at PreToolUse before `subagent.start` lands. Shared by
// fullLabel/toolLabel so the drifted twins can't diverge on this branch.
function agentLaunchLabel(a, tool) {
  if (!a.description) return ''
  return a.subagent_type ? `${tool} (${a.subagent_type}): ${a.description}` : `${tool}: ${a.description}`
}

// `compact.post` row label. Appends the serve-time reclaim delta
// (`attributes.reclaimed_tokens`, stamped by queries.py
// _attach_compaction_reclaim) as a `· freed ~N` suffix. The backend omits
// the attribute when a bracket turn is missing or the delta is non-positive,
// so the suffix only shows when the number is meaningful. Extracted so the
// already-large `spanLabel` switch doesn't grow another branch.
function compactPostLabel(a) {
  const tr = a.trigger ? ` (${a.trigger})` : ''
  const label = ft('sessions.trace_formatters.compacted', { trigger: tr })
  return a.reclaimed_tokens
    ? ft('sessions.trace_formatters.freed', { label, tokens: fmtTokens(a.reclaimed_tokens) })
    : label
}

// Row label for a `/rewind` marker. Counts come from the shallow map's
// preserved attributes (`abandoned_prompt_count`, `rolled_back_count`).
function rewindLabel(a) {
  const p = a.abandoned_prompt_count || 0
  const f = a.rolled_back_count || 0
  const parts = []
  if (p) parts.push(ft('sessions.trace_formatters.prompts', { n: p }, p))
  if (f) parts.push(ft('sessions.trace_formatters.files', { n: f }, f))
  return parts.length ? ft('sessions.trace_formatters.rewound_parts', { parts: parts.join(', ') }) : ft('sessions.trace_formatters.rewound')
}

// Row label for a `tool.*` span (or any tool-shaped attribute bag `a` with a
// `fallback` tool name). Private to `spanLabel`. Mirrors the tool.* branch of
// `fullLabel` but keyed off `a.tool_name`/`fallback` rather than the span name.
function toolLabel(a, fallback) {
  const tool = toolDisplayLabel(a.tool_name || fallback)
  if (a.command_preview) return `${tool}: ${a.command_preview}`
  const agentLaunch = (a.tool_name === 'Agent' || fallback === 'Agent') && agentLaunchLabel(a, tool)
  if (agentLaunch) return agentLaunch
  // Task tools: subject is the entire signal. Without this branch the
  // Timeline view renders 53 bare "TaskCreate"/"TaskUpdate" rows
  // indistinguishable from each other.
  if ((a.tool_name === 'TaskCreate' || fallback === 'TaskCreate') && a.subject) {
    return a.task_id ? `${tool} #${a.task_id}: ${a.subject}` : `${tool}: ${a.subject}`
  }
  if ((a.tool_name === 'TaskUpdate' || fallback === 'TaskUpdate') && a.task_id) {
    return a.status ? `${tool} #${a.task_id} → ${a.status}` : `${tool} #${a.task_id}`
  }
  if ((a.tool_name === 'TaskOutput' || fallback === 'TaskOutput') && a.task_id) {
    return a.status ? `${tool} #${a.task_id} → ${a.status}` : `${tool} #${a.task_id}`
  }
  if (a.tool_name === 'ScheduleWakeup' || fallback === 'ScheduleWakeup') {
    return `${tool}: ${scheduleWakeupParts(a).main}`
  }
  if ((a.tool_name === 'Skill' || fallback === 'Skill') && a.skill_name) {
    return `${tool}: ${a.skill_name}`
  }
  const tsTools = a.loaded_tools && a.loaded_tools.length
    ? a.loaded_tools
    : a.selected_tools
  if (tsTools && tsTools.length) {
    return `${tool}: ${tsTools.map(t => t.split('__').pop()).join(', ')}`
  }
  if (a.query) return `${tool}: ${a.query}`
  if (a.url) return `${tool}: ${a.url}`
  if (a.pattern && a.file_path) return `${tool}: ${ft('sessions.trace_formatters.pattern_in', { pattern: a.pattern, file: a.file_path.split('/').pop() })}`
  if (a.pattern) return `${tool}: ${a.pattern}`
  if (a.file_path) return `${tool}: ${a.file_path.split('/').pop()}`
  return tool
}

// Timeline/tree row label for any span. Drifted twin of `fullLabel` (see note
// there). Extracted from SessionTraceView. The `rule.check` branch delegates to
// `ruleCheckOneLiner` so the two label paths can't drift on that span.
export function spanLabel(span) {
  const a = span.attributes || {}
  switch (span.name) {
    case 'skill.read': return ft('sessions.trace_formatters.skill_read', { id: a.skill_id || '' })
    case 'skill.invoke': return ft('sessions.trace_formatters.skill_invoke', { id: a.skill_id || '' })
    case 'file.edit': return ft('sessions.trace_formatters.file_edit', { file: a.file_path ? a.file_path.split('/').pop() : '' })
    case 'plan.edit': return ft('sessions.trace_formatters.plan_edit', { file: a.file_path ? a.file_path.split('/').pop() : '' })
    case 'rule.check': return ruleCheckOneLiner(span)
    case 'memory.recall': return memoryRecallOneLiner(span)
    case 'plan.session': return ft('sessions.trace_formatters.plan_session', { file: a.plan_filename || '' })
    case 'plan.draft': return ft('sessions.trace_formatters.plan_draft', { file: a.plan_filename || '' })
    case 'plan.review': return ft('sessions.trace_formatters.plan_review', { file: a.plan_filename || '' })
    case 'plan.decision': return ft('sessions.trace_formatters.plan_decision', { decision: a.decision || '' })
    case 'plan.enter': return ft('sessions.trace_formatters.plan_enter', { file: a.plan_filename || '' })
    case 'plan.exit': return ft('sessions.trace_formatters.plan_exit')
    case 'compact.pre': {
      const tr = a.trigger ? ` (${a.trigger})` : ''
      const ci = a.custom_instructions ? `: ${a.custom_instructions.slice(0, 60)}` : ''
      return ft('sessions.trace_formatters.compacting', { trigger: tr, instructions: ci })
    }
    case 'compact.post': return compactPostLabel(a)
    case 'rewind': return rewindLabel(a)
    case 'prompt': return a.text ? plainText(a.text).slice(0, 60) : ft('sessions.trace_formatters.prompt')
    case 'conversation': return ft('sessions.trace_formatters.conversation_start')
    case 'harness.local_command': {
      const cmd = a.command_name || ft('sessions.trace_formatters.command')
      return a.args ? `${cmd} ${a.args}` : cmd
    }
    case 'harness.recap':
      return a.content ? ft('sessions.trace_formatters.recap_text', { text: a.content.slice(0, 60) }) : ft('sessions.trace_formatters.recap')
    case 'harness.api_retry':
      return apiRetryLabel(a)
    case 'harness.api_error':
      return plainText(a.label) || ft('sessions.trace_formatters.api_error')
    case 'workflow.phase':
      return a.title ? ft('sessions.trace_formatters.phase_title', { title: a.title }) : ft('sessions.trace_formatters.phase')
    case 'subagent.start': {
      const tag = subagentTag(a)
      return tag ? ft('sessions.trace_formatters.subagent', { tag }) : ft('sessions.trace_formatters.subagent_bare')
    }
    case 'subagent.stop': {
      const tag = subagentTag(a)
      return tag ? ft('sessions.trace_formatters.subagent_done_tag', { tag }) : ft('sessions.trace_formatters.subagent_done')
    }
    default:
      if (span.name === 'tool.failure') {
        const tool = toolDisplayLabel(a.tool_name || 'tool')
        const bits = [ft('sessions.trace_formatters.failed_tool', { tool })]
        if (a.is_interrupt) bits.push(ft('sessions.trace_formatters.user_interrupt'))
        if (a.error) bits.push(`— ${a.error}`)
        return bits.join(' ')
      }
      if (span.name.startsWith('tool.')) {
        return toolLabel(a, span.name.slice(5))
      }
      if (span.name.startsWith('pre_tool.')) {
        return ft('sessions.trace_formatters.pre_tool', { tool: toolDisplayLabel(a.tool_name || span.name.slice(9)) })
      }
      return span.name
  }
}

// ── Terminal flat-log labels/details (SessionTerminalLog) ────
//
// The Terminal view renders a flat two-column "SPAN · DETAIL" log. These
// formatters are a separate family from `fullLabel`/`spanLabel` above:
// the label keeps the canonical span name (e.g. `tool.Bash`) and the
// detail carries terse per-event context. Moved verbatim out of the SFC.

// Terminal-log truncate: collapses internal whitespace (newlines/tabs →
// single space) BEFORE the length check, unlike the exported `truncate`.
// Kept private so the two truncation behaviours can't be conflated.
function _terminalTruncate(text, max) {
  if (!text) return ''
  // Every terminal detail is an excerpt, so markdown marks are noise here: a
  // clipped response otherwise reads `"## Where the limi…"`.
  text = plainText(text).replace(/\s+/g, ' ').trim()
  if (text.length <= max) return text
  return text.slice(0, max) + '…'
}

// Multi-line "question → answer" preview for AskUserQuestion tool spans.
// NOT truncated — the multi-line join is rendered line-by-line by the row.
export function terminalAskQuestionPreview(a) {
  const qs = a.questions || []
  if (!qs.length) return ''
  const answers = a.answers || {}
  return qs.map(q => {
    const base = q?.question || q?.header || ''
    const text = q?.multiSelect ? ft('sessions.trace_formatters.multi_select_tag', { text: base }) : base
    const ans = answers[q?.question]
    return ans ? `${text} → ${ans}` : text
  }).join('\n')
}

// Span names that label as themselves (the canonical name is the label).
// The fallthrough already returns `n` for unknown names, so these are
// identity branches kept explicit only for documentation of coverage.
const _TERMINAL_IDENTITY_LABELS = new Set([
  'prompt', 'assistant_response',
  'skill.read', 'skill.invoke', 'skill.launch',
  'rule.check', 'subagent.start', 'subagent.stop',
  'session.start', 'session.end', 'compact.pre', 'compact.post',
  'environment.git_status', 'rewind',
])

export function terminalSpanLabel(span) {
  const n = span.name || ''
  if (_TERMINAL_IDENTITY_LABELS.has(n)) return n
  if (n.startsWith('tool.')) {
    return `tool.${toolDisplayLabel(n.slice(5))}`
  }
  if (n.startsWith('pre_tool.')) {
    return `pre_tool.${toolDisplayLabel(n.slice(9))}`
  }
  return n
}

// Detail for the non-tool span families. Returns undefined when `n` isn't
// one of them, signalling the caller to fall through to the tool branch.
const _TERMINAL_DETAIL_BUILDERS = {
  prompt: (a) => (a.text ? _terminalTruncate(a.text, 100) : ''),
  assistant_response: (a) => (a.text ? `"${_terminalTruncate(a.text, 80)}"` : ''),
  'assistant.thinking': (a) => (a.thinking_text ? _terminalTruncate(a.thinking_text, 100) : ''),
  'skill.read': (a) => a.skill_id || '',
  'skill.invoke': (a) => a.skill_id || '',
  'skill.launch': (a) => a.skill_id || '',
  'rule.check': (a) => {
    if (!a.rule_id) return ''
    return a.findings === 0 ? ft('sessions.trace_formatters.no_findings', { rule: a.rule_id }) : a.rule_id
  },
  'subagent.start': (a) => a.agent_type || (a.agent_id ? a.agent_id.slice(0, 8) : ''),
  'subagent.stop': (a) => a.agent_type || '',
  'session.start': (a) => a.cwd || a.model || '',
  'session.end': (a) => a.reason || '',
  'environment.git_status': (a) => {
    const br = a.branch ? `[${a.branch}]` : ''
    const n = a.changed_count
    const changes = n ? ft('sessions.trace_formatters.changes', { n }, n) : ft('sessions.trace_formatters.clean')
    return `${br} ${changes}`.trim()
  },
  'compact.pre': (a) => {
    const tr = a.trigger ? `[${a.trigger}]` : ''
    const ci = a.custom_instructions ? ` ${_terminalTruncate(a.custom_instructions, 80)}` : ''
    return `${tr}${ci}`.trim()
  },
  'compact.post': (a) => {
    const tr = a.trigger ? `[${a.trigger}]` : ''
    if (!a.summary) return tr
    return ft('sessions.trace_formatters.compact_summary', { trigger: tr, summary: _terminalTruncate(a.summary, 70) }).trim()
  },
  rewind: (a) => {
    const parts = []
    if (a.abandoned_prompt_count) parts.push(`${a.abandoned_prompt_count}p`)
    if (a.rolled_back_count) parts.push(`${a.rolled_back_count}f`)
    return parts.length ? `[${parts.join(', ')}]` : ''
  },
}

// Task-tool detail: subject / task-id / status are the entire signal.
function _terminalTaskDetail(n, a) {
  if (n === 'tool.TaskCreate' && a.subject) {
    return a.task_id ? `#${a.task_id}: ${a.subject}` : a.subject
  }
  if (n === 'tool.TaskUpdate' && a.task_id) {
    return a.status ? `#${a.task_id} → ${a.status}` : `#${a.task_id}`
  }
  if (n === 'tool.TaskOutput' && a.task_id) {
    return a.status ? `#${a.task_id} → ${a.status}` : `#${a.task_id}`
  }
  return undefined
}

// File / pattern tail of the tool detail (the lowest-priority attributes).
function _terminalToolFile(a) {
  if (a.pattern && a.file_path) return ft('sessions.trace_formatters.pattern_in', { pattern: a.pattern, file: a.file_path.split('/').pop() })
  if (a.pattern) return a.pattern
  if (a.file_path) {
    const fname = a.file_path.split('/').pop()
    if (a.lines) return ft('sessions.trace_formatters.file_lines', { file: fname, n: a.lines })
    return fname
  }
  return ''
}

// Detail string for a `tool.*` span. Priority order preserved verbatim
// from the original SFC switch fallthrough.
function _terminalToolDetail(n, a) {
  if (a.command_preview) return a.command_preview
  const taskDetail = _terminalTaskDetail(n, a)
  if (taskDetail !== undefined) return taskDetail
  if (n === 'tool.Skill' && a.skill_name) return a.skill_name
  if (a.questions) return terminalAskQuestionPreview(a)
  const tsTools = a.loaded_tools && a.loaded_tools.length
    ? a.loaded_tools
    : a.selected_tools
  if (tsTools && tsTools.length) {
    return tsTools.map(t => t.split('__').pop()).join(', ')
  }
  if (a.query) return a.query
  if (a.url) return a.url
  return _terminalToolFile(a)
}

export function terminalSpanDetail(span) {
  const a = span.attributes || {}
  const n = span.name || ''
  // `Object.hasOwn` so an inherited prototype key (constructor/toString/…)
  // can't masquerade as a builder — matches the original `switch` falling
  // through to the tool branch / '' for any non-listed name.
  if (Object.hasOwn(_TERMINAL_DETAIL_BUILDERS, n)) return _TERMINAL_DETAIL_BUILDERS[n](a)
  if (n.startsWith('tool.')) return _terminalToolDetail(n, a)
  if (n.startsWith('pre_tool.')) return a.tool_name || ''
  return ''
}

// ── Tool group badges (sidebar token rollup) ────────────────

function toolGroupBadge(entry) {
  return Object.defineProperty(entry, 'group', {
    get() { return ft(`sessions.trace_formatters.tool_groups.${this.groupKey}`) },
    enumerable: true,
  })
}

const _TOOL_BADGE_FS = toolGroupBadge({ label: 'FS', classes: 'bg-amber-100 text-amber-800', groupKey: 'read_write', order: 1 })
const _TOOL_BADGE_SH = toolGroupBadge({ label: 'SH', classes: 'bg-slate-200 text-slate-700', groupKey: 'shell', order: 2 })
const _TOOL_BADGE_AGT = toolGroupBadge({ label: 'AGT', classes: 'bg-pink-100 text-pink-800', groupKey: 'agents_skills', order: 3 })
const _TOOL_BADGE_BG = toolGroupBadge({ label: 'BG', classes: 'bg-orange-100 text-orange-800', groupKey: 'background', order: 4 })
const _TOOL_BADGE_NET = toolGroupBadge({ label: 'NET', classes: 'bg-purple-100 text-purple-800', groupKey: 'network', order: 5 })
const _TOOL_BADGE_MCP = toolGroupBadge({ label: 'MCP', classes: 'bg-cyan-100 text-cyan-800', groupKey: 'mcp', order: 6 })
const _TOOL_BADGE_AI = toolGroupBadge({ label: 'AI', classes: 'bg-emerald-100 text-emerald-800', groupKey: 'model_output', order: 7 })
const _TOOL_BADGE_TH = toolGroupBadge({ label: 'TH', classes: 'bg-amber-200 text-amber-900', groupKey: 'thinking', order: 8 })
const _TOOL_BADGE_SYS = toolGroupBadge({ label: 'SYS', classes: 'bg-slate-100 text-slate-600', groupKey: 'system', order: 9 })

export function toolBadge(fullName) {
  if (!fullName) return _TOOL_BADGE_SYS
  if (fullName === 'assistant_text') return _TOOL_BADGE_AI
  if (fullName === 'assistant_thinking') return _TOOL_BADGE_TH
  if (fullName.startsWith('mcp__')) return _TOOL_BADGE_MCP
  if (['Read', 'Write', 'Edit', 'MultiEdit', 'NotebookEdit'].includes(fullName)) {
    return _TOOL_BADGE_FS
  }
  if (fullName === 'Bash') return _TOOL_BADGE_SH
  if (['WebFetch', 'WebSearch'].includes(fullName)) return _TOOL_BADGE_NET
  if (['Agent', 'Skill', 'AskUserQuestion', 'ToolSearch'].includes(fullName)) {
    return _TOOL_BADGE_AGT
  }
  if (['TaskCreate', 'TaskUpdate', 'TaskStop', 'TaskGet', 'TaskList',
       'TaskOutput', 'ScheduleWakeup', 'CronCreate', 'CronDelete',
       'CronList'].includes(fullName)) {
    return _TOOL_BADGE_BG
  }
  return _TOOL_BADGE_SYS
}

// ── Span status / colour ────────────────────────────────────

export function dotColor(name) {
  const map = {
    'prompt': 'bg-purple-500',
    'task.notification': 'bg-amber-500',
    'assistant_response': 'bg-emerald-500',
    'assistant.thinking': 'bg-amber-400',
    'skill.read': 'bg-green-500',
    'skill.invoke': 'bg-green-600',
    'file.edit': 'bg-orange-500',
    'plan.edit': 'bg-green-600',
    'rule.check': 'bg-red-500',
    'memory.recall': 'bg-fuchsia-500',
    'subagent.start': 'bg-pink-500',
    'harness.local_command': 'bg-teal-500',
    'harness.recap': 'bg-indigo-400',
    'harness.api_retry': 'bg-red-500',
    'harness.api_error': 'bg-red-500',
    'environment.git_status': 'bg-cyan-600',
  }
  if (map[name]) return map[name]
  if (name && name.startsWith('tool.')) return 'bg-blue-500'
  return 'bg-slate-400'
}

export function isRejectedToolSpan(span) {
  return Boolean(span?.attributes?.rejected)
}

export function isDeniedToolSpan(span) {
  return Boolean(span?.attributes?.denied)
}

export function isErrorToolSpan(span) {
  return span?.name?.startsWith('tool.failure') || isRejectedToolSpan(span)
}

// A hard user rejection ("deny") reads as a decision, not an accident; only an
// unclassified deny falls back to Claude Code's own terminal wording.
export function denyBadgeLabel(span) {
  const kind = span?.attributes?.deny_kind
  if (kind === 'chat') return ft('sessions.trace_formatters.chat_instead')
  return kind === 'deny' ? ft('sessions.trace_formatters.denied') : ft('sessions.trace_formatters.interrupted')
}

export function toolRowDotClass(span) {
  if (isDeniedToolSpan(span)) return 'bg-amber-400'
  if (isErrorToolSpan(span)) return 'bg-red-500'
  // Most thinking spans arrive with no captured text, so their node says only
  // "time passed here". A content colour would promise a payload that isn't
  // there; the neutral keeps the coloured nodes meaning something.
  if (isEmptyThinkingSpan(span)) return 'bg-slate-300'
  return dotColor(span.name)
}

export function isEmptyThinkingSpan(span) {
  return span?.name === 'assistant.thinking' && !span?.attributes?.thinking_text
}

export function toolRowTextClass(span) {
  if (span?.name?.startsWith('tool.failure')) return 'text-red-600'
  if (span?.name === 'harness.api_retry' || span?.name === 'harness.api_error') return 'text-red-600'
  if (isRejectedToolSpan(span)) return 'text-red-700'
  if (isDeniedToolSpan(span)) return 'text-amber-800'
  return 'text-slate-700'
}

// ── Conversation spine row composition ───────────────────────
//
// The conversation spine renders an event title-first: a bold semantic verb
// ("Read") followed by its subject ("middleware.ts"). `fullLabel` stays the
// single place that knows how to describe a span, so the subject is derived
// by stripping the title `fullLabel` already emitted rather than re-deriving
// every attribute branch here.

// Message keys; `rowParts` renders them through the active locale.
const _ROW_TITLES = {
  // Focus's fold strip renders these as bare rows, where the raw span name is
  // the only thing the reader would see. Their full cards carry their own
  // headings, so these titles never showed up before.
  'assistant.thinking': 'sessions.row_titles.thinking',
  'rule.check': 'sessions.row_titles.rule_check',
  'memory.recall': 'sessions.row_titles.recall',
  'harness.recap': 'sessions.row_titles.recap',
  'harness.local_command': 'sessions.row_titles.command',
  'harness.api_retry': 'sessions.row_titles.api_retry',
  'harness.api_error': 'sessions.row_titles.api_error',
  'skill.read': 'sessions.row_titles.skill_read',
  'skill.invoke': 'sessions.row_titles.skill',
  'file.edit': 'sessions.row_titles.edit',
  'plan.edit': 'sessions.row_titles.plan_edit',
  'subagent.start': 'sessions.row_titles.subagent',
  'subagent.stop': 'sessions.row_titles.subagent_done',
  'task.notification': 'sessions.row_titles.notification',
  'workflow.phase': 'sessions.row_titles.phase',
  'workflow.agent_result': 'sessions.row_titles.agent_result',
  'assistant_response': 'sessions.row_titles.response',
}

// Last resort for a span the table above has no entry for. Focus's condensed
// tier is the DEFAULT tier, so every kind that is neither promoted nor folded
// lands in a row whose title used to be the raw dotted name — `task.notification`
// where the card said "Background task". The namespace is already carried by
// the row's dot colour, so the leaf is the readable half.
function humanizeSpanName(name) {
  const leaf = (name.split('.').pop() || name).replace(/[_-]+/g, ' ').trim()
  if (!leaf) return name
  return leaf.charAt(0).toUpperCase() + leaf.slice(1)
}

function _stripTitle(full, title) {
  if (full === title) return ''
  if (full.startsWith(title)) return full.slice(title.length).replace(/^[:\s]+/, '')
  return full
}

export function rowParts(span) {
  const name = span?.name || ''
  const a = span?.attributes || {}
  if (a.codex_cell_id) {
    const status = a.status || ({ OK: 'completed', ERROR: 'failed' }[span.status_code] || 'running')
    return { title: fullLabel(span), subject: ft(`sessions.trace_formatters.codex_cell_status.${status}`) }
  }
  if (name === 'tool.failure') {
    const prefix = ft('sessions.trace_formatters.failed_tool', { tool: '' }).trim()
    return { title: ft('sessions.row_titles.failed'), subject: _stripTitle(fullLabel(span), prefix) }
  }
  if (name.startsWith('tool.')) {
    const title = toolDisplayLabel(name.slice(5))
    return { title, subject: _stripTitle(fullLabel(span), title) }
  }
  switch (name) {
    case 'assistant.thinking':
      return { title: ft(_ROW_TITLES[name]), subject: '' }
    case 'rule.check':
      return { title: ft(_ROW_TITLES[name]), subject: a.file_path ? a.file_path.split('/').pop() : (a.rule_id || '') }
    case 'memory.recall':
      // These spans carry no `query` — the attribute set is block/hit_count/
      // hits/mode/topic — so keying off one rendered a bare "Recall" for all
      // 672 of them. `memoryRecallOneLiner` is the existing resolver.
      return { title: ft(_ROW_TITLES[name]), subject: memoryRecallOneLiner(span) }
    case 'harness.recap':
    case 'harness.local_command':
      return { title: ft(_ROW_TITLES[name]), subject: plainText(a.content) || a.command || '' }
    case 'harness.api_retry':
      return { title: ft(_ROW_TITLES[name]), subject: apiRetryLabel(a) }
    case 'harness.api_error':
      return { title: ft(_ROW_TITLES[name]), subject: plainText(a.label) }
    case 'skill.read':
    case 'skill.invoke':
      return { title: ft(_ROW_TITLES[name]), subject: a.skill_id || '' }
    case 'file.edit':
    case 'plan.edit':
      return { title: ft(_ROW_TITLES[name]), subject: a.file_path ? a.file_path.split('/').pop() : '' }
    case 'subagent.start':
      return { title: ft(_ROW_TITLES[name]), subject: a.agent_type || '' }
    case 'subagent.stop':
      return {
        title: ft(_ROW_TITLES[name]),
        subject: [a.agent_type, plainText(a.result_preview)].filter(Boolean).join(' — '),
      }
    case 'task.notification':
      // `text` is the raw <task-notification> harness envelope; `summary` is
      // the sentence a human wrote. `fullLabel` already picks the latter.
      return { title: ft(_ROW_TITLES[name]), subject: plainText(a.summary) || '' }
    case 'workflow.phase':
      return {
        title: ft(_ROW_TITLES[name]),
        subject: [a.index != null ? `${a.index}.` : '', a.title || '', a.detail || '']
          .filter(Boolean).join(' '),
      }
    case 'workflow.agent_result':
      return { title: ft(_ROW_TITLES[name]), subject: a.label || a.agent_type || '' }
    case 'assistant_response':
      return { title: ft(_ROW_TITLES[name]), subject: plainText(a.text) }
  }
  return { title: humanizeSpanName(name), subject: '' }
}

// ── Span category buckets (Terminal filter bar + /live filter sheet) ──
//
// ONE source for the category split, chip list, and search haystack —
// shared by SessionTerminalLog (desktop) and the /live mobile card
// (utils/liveRows.js). Moved verbatim out of SessionTerminalLog.

// File-mutating tools. They are `tool.*` spans but bucket under `edit`
// (not the generic `tool` pill) so the edit filter mirrors the Sessions
// list's Edits column. Must be checked before the tool-prefix rule.
export const EDIT_TOOL_NAMES = new Set([
  'tool.Edit', 'tool.Write', 'tool.MultiEdit', 'tool.NotebookEdit', 'tool.apply_patch',
])

// Categorize a span into one of the visible buckets (excluding 'all').
// Server-side tools (advisor today, any future ones with
// attributes.server_side) bucket separately from local tools so users
// can isolate model-to-model calls — they look like a tool span but
// cost orders of magnitude more and carry a textual reply.
export function categoryOf(span) {
  const n = span.name || ''
  if (n === 'prompt') return 'prompt'
  if (n === 'assistant_response') return 'assistant'
  if (n === 'assistant.thinking') return 'thinking'
  if (span.attributes?.server_side || n === 'tool.advisor') return 'advisor'
  if (EDIT_TOOL_NAMES.has(n)) return 'edit'
  if (n.startsWith('tool.') || n.startsWith('pre_tool.')) return 'tool'
  if (n === 'skill.read' || n === 'skill.invoke' || n === 'skill.launch') return 'skill'
  if (n === 'rule.check') return 'rule'
  return 'other'
}

// Chip palette mirrors the dot color used per row. Soft tints for the
// chip background, saturated dots — matches the sketch.
// `label` is a getter so the chip renders in the active locale.
export const SPAN_CATEGORIES = [
  { id: 'all', dotClass: 'bg-slate-400' },
  { id: 'prompt', dotClass: 'bg-purple-500' },
  { id: 'assistant', dotClass: 'bg-emerald-500' },
  { id: 'thinking', dotClass: 'bg-amber-400' },
  { id: 'tool', dotClass: 'bg-blue-500' },
  { id: 'advisor', dotClass: 'bg-violet-500' },
  { id: 'skill', dotClass: 'bg-green-500' },
  { id: 'edit', dotClass: 'bg-orange-500' },
  { id: 'rule', dotClass: 'bg-red-500' },
  { id: 'other', dotClass: 'bg-slate-400' },
].map(c => Object.defineProperty(c, 'label', {
  get() { return ft(`sessions.session_terminal_log.categories.${this.id}`) },
  enumerable: true,
}))

export function spanMatchesSearch(span, q) {
  if (!q) return true
  const a = span.attributes || {}
  const hay = [
    span.name,
    a.file_path,
    a.tool_name,
    a.command_preview,
    a.pattern,
    a.skill_id,
    a.rule_id,
    a.plan_filename,
    a.text,
    a.questions && a.questions.map(x => x.question).join(' '),
    a.answers && Object.values(a.answers).join(' '),
  ].filter(Boolean).join(' ')
  const needle = searchText(q).toLowerCase()
  // A query made only of markdown marks normalizes to nothing, and '' is a
  // substring of everything — matching the whole trace. Fall back to the raw
  // query so searching for a literal backtick still means something.
  if (!needle) return hay.toLowerCase().includes(q.toLowerCase())
  return searchText(hay).toLowerCase().includes(needle)
}

// ── Task row chips ──────────────────────────────────────────

// Status chip rendered before the label on task spans. TaskCreate
// implicitly puts the task into `pending`; TaskUpdate carries the new
// status in attributes. The chip lets the reader scan a column of task
// rows and tell created-vs-completed-vs-in_progress at a glance instead
// of parsing the `→ status` suffix on every row.
export function taskRowStatus(span) {
  if (span.name === 'tool.TaskCreate') return 'pending'
  if (span.name === 'tool.TaskUpdate') {
    const s = span.attributes?.status
    if (s === 'completed' || s === 'in_progress' || s === 'pending') return s
  }
  return null
}

export function taskRowIcon(status) {
  if (status === 'completed') return '☑'
  if (status === 'in_progress') return '◐'
  return '☐'
}

export function taskRowIconClass(status) {
  if (status === 'completed') return 'text-emerald-600'
  if (status === 'in_progress') return 'text-amber-600'
  return 'text-slate-400'
}

// ── Diff op labels ──────────────────────────────────────────

export function diffOpLabel(op) {
  if (op === 'write' || op === 'create') return ft('sessions.trace_formatters.op_create')
  if (op === 'delete') return ft('sessions.trace_formatters.op_delete')
  return ft('sessions.trace_formatters.op_update')
}

// A file-mutating Bash call's headline: how many files the command changed
// and the line totals across the diffs Claude Code supplied for them.
//
// The count reads BOTH accounts of "how many files" and takes the larger:
// `bash_edits` + `bash_edit_more` (what the capture built) and
// `bash_edit_files` (what Claude Code listed). They agree by invariant, but a
// span that carries only one of them must still say a number.
export function bashEditSummary(attributes) {
  const a = attributes || {}
  const edits = a.bash_edits || []
  const count = Math.max(edits.length + (a.bash_edit_more || 0), (a.bash_edit_files || []).length)
  return {
    count,
    label: ft('sessions.trace_formatters.edited_files', { n: count }, count),
    added: edits.reduce((n, e) => n + (e.added_lines || 0), 0),
    removed: edits.reduce((n, e) => n + (e.removed_lines || 0), 0),
  }
}

// Does this Bash span carry evidence of a file change? The predicate is shared
// by the card chain's branch guard, BashCard's disclosure, and dispatch's tier
// and fold buckets — a silent `sed -i` has no stdout, no stderr and a command
// under the preview cap, so without this it fell through to a bodyless row.
export function hasBashEdits(attributes) {
  const a = attributes || {}
  return Boolean((a.bash_edits || []).length || (a.bash_edit_files || []).length)
}

// The shell a backgrounded Bash call left running: its declared intent, the
// harness's task id, and the lifecycle the serve-time join stamped on the span
// (`lib/trace/merge.py::_link_background_tasks`). `null` for an ordinary
// foreground call, which is what every caller branches on.
export function backgroundShell(attributes) {
  const a = attributes || {}
  const taskId = a.background_task_id || ''
  if (!taskId && a.run_in_background !== true) return null
  return {
    taskId,
    // No task id yet means the response that carries it never arrived, so the
    // launch is all we know — unless the call was interrupted/settled before
    // a task id was assigned, in which case it is stopped rather than launching.
    status: taskId
      ? (a.background_status || 'running')
      : (a.background_status || ((a.interrupted || a.is_interrupt || a.denied) ? 'stopped' : 'launching')),
    elapsedMs: a.background_elapsed_ms || 0,
    summary: a.background_summary || '',
    outputFile: a.background_output_file || '',
  }
}

// Does this Bash span deserve the full Shell card rather than a bare inline
// row? Output, an interruption, a long command, a file change — or a
// background shell, whose whole story is the lifecycle and never stdout.
export function rendersAsBashCard(attributes) {
  const a = attributes || {}
  return Boolean(a.stdout || a.stderr || a.interrupted || a.command
    || hasBashEdits(a) || backgroundShell(a))
}

export function diffFileName(span) {
  const fp = span?.attributes?.file_path
  if (!fp) return ''
  const slash = fp.lastIndexOf('/')
  return slash >= 0 ? fp.slice(slash + 1) : fp
}

// ── Prompt preview (rail / collapsed prompt cards) ──────────

const PROMPT_PREVIEW_MAX_CHARS = 1800
const PROMPT_PREVIEW_MAX_LINES = 16

export function promptPreviewText(prompt) {
  const raw = prompt?.attributes?.expanded_text || prompt?.attributes?.text || ''
  if (!raw) return ''
  let preview = plainText(readableCodexText(raw))
  if (preview.length > PROMPT_PREVIEW_MAX_CHARS) {
    preview = preview.slice(0, PROMPT_PREVIEW_MAX_CHARS).trimEnd() + '…'
  }
  const lines = preview.split('\n')
  if (lines.length > PROMPT_PREVIEW_MAX_LINES) {
    preview = lines.slice(0, PROMPT_PREVIEW_MAX_LINES).join('\n').trimEnd() + '\n…'
  }
  return preview
}

export function promptPreviewMeta(prompt) {
  const text = prompt?.attributes?.text || ''
  const imageCount = prompt?.attributes?.image_indices?.length || 0
  const imageTokens = prompt?.attributes?.image_tokens_estimate || 0
  const truncated = promptPreviewText(prompt) !== text
  return { imageCount, imageTokens, truncated }
}

// A prompt row that is still a live `promptlive-` placeholder (its real
// `prompt-<uuid>` anchor never landed) is "unresolved": the serve-time merge
// would have dropped it the moment the anchor arrived. The only such row that
// survives to the client is the single newest one — in a live session that's
// the in-flight prompt, so callers gate on the session having ended before
// treating it as stranded. A stranded placeholder is typically a scheduled /
// loop wakeup (delivered as a plain UserPromptSubmit, never anchored) or an
// interrupted final prompt — neither is a turn the user actually typed.
export function isUnresolvedPrompt(prompt) {
  return (
    prompt?.name === 'prompt' &&
    prompt?.status_code === 'PENDING' &&
    typeof prompt?.span_id === 'string' &&
    prompt.span_id.startsWith('promptlive-')
  )
}

// ── AskUserQuestion answer rendering ────────────────────────

// Options used to be stored as bare strings (the label). New traces
// store the full `{label, description, preview?}` object so the panel
// can render the description the user saw in the terminal. Helpers
// normalise both shapes.

function _askAnswer(span, q) {
  const answers = span?.attributes?.answers || {}
  return answers[q?.question]
}

export function askOptLabel(opt) {
  if (opt && typeof opt === 'object') return opt.label
  return opt
}

export function askOptDescription(opt) {
  return opt && typeof opt === 'object' ? (opt.description || '') : ''
}

export function askIsChosen(span, q, opt) {
  const ans = _askAnswer(span, q)
  if (!ans) return false
  const label = askOptLabel(opt)
  if (q?.multiSelect && Array.isArray(ans)) return ans.includes(label)
  return ans === label
}

export function askFreeText(span, q) {
  const ans = _askAnswer(span, q)
  if (!ans || typeof ans !== 'string') return ''
  const labels = (q?.options || []).map(askOptLabel)
  if (labels.includes(ans)) return ''
  return ans
}

export function askNote(span, q) {
  const ann = span?.attributes?.annotations || {}
  return ann[q?.question]?.notes || ''
}

// How many answers a question takes is otherwise invisible: both modes render
// the same option list, and the old `· multi-select` header suffix vanished
// whenever the question carried no header. Every ask surface states the mode
// on its own line and marks options with the matching control glyph.
export function askModeLabel(multi) {
  return multi ? ft('sessions.trace_formatters.multi_select') : ft('sessions.trace_formatters.single_select')
}

export function askModeMark(multi) {
  return multi ? '☑' : '◉'
}

export function askOptMark(multi, chosen) {
  if (multi) return chosen ? '☑' : '☐'
  return chosen ? '✓' : '○'
}

// ── Live-span reconcile ──────────────────────────────────────

// Reserved live-placeholder span_id prefixes (lib/trace/pending_spans.py).
const PENDING_SPAN_ID_PREFIXES = ['promptlive-', 'pending-', 'permreq-']

export function isPendingPlaceholderId(spanId) {
  return typeof spanId === 'string'
    && PENDING_SPAN_ID_PREFIXES.some(p => spanId.startsWith(p))
}

// Converge the append-only `session.spans` (which feeds the conversation cards)
// to the server's reconciliation. `mergeLoadedSpans` is an append/update-only
// keyed merge — it never removes — so a placeholder the serve-time merge has
// since dropped (a `promptlive-` prompt promoted to its anchor, or a
// `pending-`/`permreq-`/`permission.request` tool/permission placeholder
// superseded by its resolved span) lingers and renders a SECOND, duplicate
// card next to the real one. The server is the single reconciliation authority:
// the `/map?shallow=1` response lists `retired_span_ids` (PENDING rows the
// merge dropped from the live window), and we drop exactly those. A still-live
// placeholder is never in that list, so instant feedback is preserved; loaded-
// older history and `/children`-fetched spans are untouched.
export function dropRetiredSpans(spans, retiredIds) {
  const retired = retiredIds instanceof Set ? retiredIds : new Set(retiredIds || [])
  if (!retired.size) return spans || []
  return (spans || []).filter(s => !retired.has(s?.span_id))
}

// The other half of that convergence, for the placeholders `retired_span_ids`
// structurally cannot name. The server computes that list from the REQUESTED
// WINDOW's raw rows, so a placeholder whose turn anchor has since slid out of
// the newest page is never listed again — one missed poll (a hidden tab) and it
// is stranded, still PENDING, rendering a running chip that never stops.
//
// A live placeholder is always the NEWEST row the session has, so one sorting
// below the fresh page's oldest anchor has been superseded by a row this client
// never saw. Both halves of the test are load-bearing: a reserved prefix alone
// is not proof (a resolved `pending-<tool_use_id>` row keeps its id, and merge
// DEMOTES a superseded placeholder to an ERROR row the feed still renders).
// `id`-less rows are kept — no id is no evidence.
export function dropStalePendingSpans(spans, minFreshId) {
  if (!minFreshId) return spans || []
  return (spans || []).filter(s => !(
    s?.status_code === 'PENDING'
    && isPendingPlaceholderId(s?.span_id)
    && (s?.id ?? Infinity) < minFreshId))
}

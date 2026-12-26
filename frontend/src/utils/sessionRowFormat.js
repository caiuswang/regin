// Presentation helpers shared by every session-list surface (grid row, mobile
// card, group headers). Kept out of the SFCs so each stays under the Vue
// complexity thresholds and so the desktop and mobile renderings can never
// disagree about what a row *says*.
import { formatter } from '../i18n/active.js'
import { parseLocalIso } from './sessionActivity.js'
import { taskTitle } from './taskTitle.js'
import { fmtLocalDateTime } from './time.js'

export function titlePreview(title, cap = 70) {
  if (!title) return ''
  const firstLine = title.split('\n')[0].trim()
  return firstLine.length > cap ? firstLine.slice(0, cap) + '…' : firstLine
}

// The title a row shows: the server-resolved `display_title` (stored title,
// else the launching task's, else the first prompt), newlines collapsed so
// a skill-name first line is followed by the prompt it introduced. Length is
// left to the CSS 2-line clamp.
// Task titles (and the prompts a task run opens with) cite their feature as
// `[F<id> …](feature:<id>)`; read as words, the way TaskRow shows them.
export function rowTitleFull(s) {
  const raw = s?.display_title ?? s?.title
  return raw ? taskTitle({ title: raw }) : undefined
}

export function rowTitle(s) {
  return (rowTitleFull(s) ?? '').replace(/\s+/g, ' ').trim()
}

function primaryFeature(s) {
  const features = s?.features || []
  return features.find(f => f.is_primary) || features[0] || null
}

export function featureLine(s) {
  const f = primaryFeature(s)
  return f ? `#${f.id} ${f.title ?? ''}`.trim() : ''
}

export function featureMoreLabel(s) {
  const n = (s?.features || []).length
  return n > 1 ? `+${n - 1}` : ''
}

export function featureListTitle(s) {
  return (s?.features || []).map(f => `#${f.id} ${f.title ?? ''}`.trim()).join('\n')
}

export function shortTestName(nodeid) {
  if (!nodeid) return ''
  const idx = nodeid.indexOf('::')
  return idx >= 0 ? nodeid.slice(idx + 2) : nodeid
}

export function fmtDate(iso) {
  return fmtLocalDateTime(iso) || '-'
}

export function totalMs(s) {
  const a = parseLocalIso(s.started_at)
  const b = parseLocalIso(s.last_seen)
  return a && b ? b.getTime() - a.getTime() : 0
}

export function timeTitle(s) {
  return formatter().t('sessions.session_row_format.time_title',
    { started: fmtDate(s.started_at), seen: fmtDate(s.last_seen) })
}

// The context meter's fill colour tracks headroom, not identity: green under
// half, amber past half, red past 80% — the point where compaction is near.
export function contextTone(pct) {
  if (pct == null) return 'none'
  if (pct >= 80) return 'danger'
  if (pct >= 50) return 'warn'
  return 'ok'
}

// The 7 per-session counts collapse to one Activity cell: spans + edits stay
// visible, the rest fold behind a "+N more" hint whose tooltip enumerates the
// non-zero ones.
const FOLDED_METRICS = ['tool_calls', 'skill_reads', 'rule_checks', 'plans', 'prompts']

function foldedNonzero(s) {
  return FOLDED_METRICS.filter(key => (s[key] || 0) > 0)
}

export function activityMoreLabel(s) {
  const n = foldedNonzero(s).length
  return n ? formatter().t('sessions.session_row_format.more', { n }) : ''
}

export function activityMoreTitle(s) {
  const { t } = formatter()
  const parts = foldedNonzero(s).map(key => t(`sessions.session_row_format.metric.${key}`, { n: s[key] }))
  return parts.length ? parts.join(' · ') : t('sessions.session_row_format.no_other')
}

// One presentation entry per non-interactive run origin (the origins the
// server's workflow=hide toggle filters). Adding a run origin means one entry
// here plus its icon branch in SessionAgentIcon.
const RUN_ORIGIN_META = {
  workflow: { labelKey: 'sessions.session_row_format.run.workflow', tone: 'workflow' },
  'llm-stage': { labelKey: 'sessions.session_row_format.run.llm_stage', tone: 'llm-stage' },
}

const AGENT_KIND_LABEL_KEY = {
  agy: 'sessions.session_row_format.agent.agy',
  claude: 'sessions.session_row_format.agent.claude',
  codex: 'sessions.session_row_format.agent.codex',
  kimi: 'sessions.session_row_format.agent.kimi',
  codebuddy: 'sessions.session_row_format.agent.codebuddy',
  workbuddy: 'sessions.session_row_format.agent.workbuddy',
}

export function agentTypeLabel(s) {
  const { t } = formatter()
  const run = RUN_ORIGIN_META[s.origin]
  if (run) return t(run.labelKey)
  const kindKey = AGENT_KIND_LABEL_KEY[s.agent_kind]
  if (kindKey) return t(kindKey)
  return s.agent_type
    ? t('sessions.session_row_format.agent_type', { type: s.agent_type })
    : t('sessions.session_row_format.agent_generic')
}

export function agentTypeTone(s) {
  const run = RUN_ORIGIN_META[s.origin]
  if (run) return run.tone
  return AGENT_KIND_LABEL_KEY[s.agent_kind] ? s.agent_kind : 'generic'
}

export function primaryRepo(s) {
  if (!s.repos || !s.repos.length) return null
  return s.primary_repo || s.repos[0].name
}

export function otherRepoTitle(s) {
  const repos = (s.repos || []).filter(r => !r.is_primary).map(r => r.name).join(', ')
  return formatter().t('sessions.session_row_format.also_touched', { repos })
}

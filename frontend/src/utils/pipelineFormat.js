// Shared readings for the Pipeline shell's Overview and Features tabs.

import { formatter } from '../i18n/active.js'
import { stageWord } from './featureStages.js'
import { fmtAgo, localDay } from './time.js'

//: The four live stages in track order, and the tone each one wears in a bar,
//: a legend dot and a stage label. Abandoned is never drawn.
export const STAGES = ['spec', 'building', 'shipped', 'escaped']

export const STAGE_TONE = {
  spec: 'idle', building: 'info', shipped: 'success', escaped: 'warning',
}

//: The Overview's bar fills (spec · Loop facts): neutral by how far a part has
//: got, and coloured only where a human must act or something failed. Keys are
//: `lib/pipeline/overview.py`'s loop parts and a stage bar's stages.
export const LOOP_FILL = {
  idea: 'unstarted', spec: 'unstarted',
  armed: 'flight', queued: 'flight', running: 'flight', building: 'flight', open: 'flight',
  done: 'settled', shipped: 'settled', closed: 'settled',
  escaped: 'human', triage: 'human',
  failed: 'danger',
}

export function loopParts(parts) {
  return (parts || []).map(p => ({ ...p, tone: LOOP_FILL[p.key] || 'unstarted' }))
}

//: The facts a loop stage prints, as `[part key, words key, tone]`: only the
//: counts that move or ask for a decision. `ready` is the run-next count, not
//: a loop part.
const LOOP_FACTS = {
  Tasks: [['running', 'pipeline.pipeline_format.loop_fact.running'], ['ready', 'pipeline.pipeline_format.loop_fact.ready'], ['failed', 'pipeline.pipeline_format.loop_fact.failed', 'danger']],
  Features: [['building', 'pipeline.pipeline_format.loop_fact.building'], ['spec', 'pipeline.pipeline_format.loop_fact.in_spec'], ['escaped', 'pipeline.pipeline_format.loop_fact.escaped', 'warn']],
  Defects: [['open', 'pipeline.pipeline_format.loop_fact.open'], ['triage', 'pipeline.pipeline_format.loop_fact.to_triage', 'warn']],
}

/** One loop part's count, 0 when the stage or the part is absent. */
export function loopCount(loop, label, key) {
  const stage = (loop?.stages || []).find(s => s.label === label)
  return Number(stage?.parts?.find(p => p.key === key)?.n || 0)
}

// Every printed fact is a way to exactly its rows: the task groups by the
// next-step list's own group key, the feature stages by the stage filter.
// The triage queue is the Features tab's rail, which ignores the scope (D1).
function loopFactLink(label, key, scope) {
  if (label === 'Tasks') return { path: '/tasks', query: { ...scope, view: 'list', group: key } }
  if (label === 'Features') return { path: '/features', query: { ...scope, stage: key } }
  if (key === 'open') return { path: '/defects', query: { ...scope, status: 'open', queue: 'out' } }
  return { path: '/features', query: { ...scope } }
}

/** A loop stage's non-zero facts, each with the link to its rows. */
export function loopFacts(stage, ready, scope = {}) {
  const { t } = formatter()
  const n = key => (key === 'ready' ? ready : stage.parts.find(p => p.key === key)?.n || 0)
  return (LOOP_FACTS[stage.label] || [])
    .map(([key, wordsKey, tone]) => ({ key, words: t(wordsKey), tone, n: n(key), to: loopFactLink(stage.label, key, scope) }))
    .filter(f => f.n > 0)
}

/** The loop's return edge as a sentence; '' when no fix task carries a defect. */
export function loopNote(fixTasks) {
  const n = fixTasks || 0
  if (!n) return ''
  return formatter().t('pipeline.pipeline_format.loop_note', { n }, n)
}

export function loopBar(bar) {
  const { t } = formatter()
  return STAGES.map(key => ({ key, label: stageWord(key, t), n: Number(bar?.[key] || 0), tone: LOOP_FILL[key] }))
}

export function stageParts(bar) {
  return STAGES.map(key => ({ key, n: Number(bar?.[key] || 0), tone: STAGE_TONE[key] }))
}

/** "Sep 25" — a defect's opened date on a triage card. */
export function monthDay(iso) {
  return localDay(iso)
}

/** "D-94" — the defect id as the redesign prints it. */
export function defectRef(id) {
  return `D-${id}`
}

/** A run-next row's second line, composed from the fields the API names. */
export function runNextSub(row) {
  const { t } = formatter()
  const parts = []
  if (row.fixes_defects?.length) {
    parts.push(t('pipeline.pipeline_format.fix_for', { refs: row.fixes_defects.map(defectRef).join(', ') }))
  }
  if (row.feature_id) {
    const feature = `#${row.feature_id} ${row.feature_title || ''}`.trim()
    parts.push(row.step
      ? t('pipeline.pipeline_format.feature_step', { feature, n: row.step.n, of: row.step.of })
      : feature)
  }
  return parts.length ? parts.join(' · ') : t('pipeline.pipeline_format.no_feature')
}

/** A running row's second line: the run-next line, plus the attempt once it is a retry. */
export function runningSub(row) {
  const sub = runNextSub(row)
  return row.live?.attempt > 1
    ? formatter().t('pipeline.pipeline_format.attempt', { sub, n: row.live.attempt })
    : sub
}

/** "14 turns · $0.82" — what the running session has spent so far; blank parts drop out. */
export function runningMeta(row) {
  const parts = []
  if (row.turns != null) parts.push(formatter().t('pipeline.pipeline_format.turns', { n: row.turns }, row.turns))
  if (row.cost_usd != null) parts.push(`$${Number(row.cost_usd).toFixed(2)}`)
  return parts.join(' · ')
}

/** "active 2h ago" — a project row's activity line. */
export function projectActivity(row) {
  const active = fmtAgo(row.last_activity, { style: 'narrow' })
  const { t } = formatter()
  return active ? t('pipeline.pipeline_format.active', { ago: active }) : t('pipeline.pipeline_format.no_activity')
}

/** "3 escaped · 4 open defects" — what asks for a look; '' when nothing does. */
export function projectAttention(row) {
  const { t } = formatter()
  return [
    row.escaped ? t('pipeline.pipeline_format.escaped', { n: row.escaped }) : '',
    row.open_defects ? t('pipeline.pipeline_format.open_defects', { n: row.open_defects }, row.open_defects) : '',
  ].filter(Boolean).join(' · ')
}

//: A feature's defects as one phrase. `open / total` read as a progress
//: fraction — "0 / 3" looked like nothing fixed when all three were closed.
export function defectTally(defects) {
  const total = Number(defects?.total || 0)
  const open = Number(defects?.open || 0)
  const { t } = formatter()
  if (!total) return t('pipeline.pipeline_format.defects_none')
  return open
    ? t('pipeline.pipeline_format.defects_open', { open, total })
    : t('pipeline.pipeline_format.defects_closed', { total })
}

//: `Defect.round` counts reopenings of ONE defect; it is not the feature's
//: round, and "round 1" on every card read as though it were. Blank until
//: the defect has actually been reopened.
export function reopenedLabel(round) {
  const reopens = Number(round || 1) - 1
  return reopens > 0 ? formatter().t('pipeline.pipeline_format.reopened', { n: reopens }) : ''
}

//: A defect's symptom as a list row reads it: the first non-empty line, with
//: an embedded `![](image:N)` named rather than drawn.
export function symptomFirstLine(symptom) {
  const line = String(symptom || '').split('\n').find(l => l.trim()) || ''
  return line.trim().replace(/!\[[^\]]*\]\(image:(\d+)\)/g,
    (_, n) => formatter().t('pipeline.pipeline_format.image_ref', { n }))
}

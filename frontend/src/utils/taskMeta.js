// The vocabulary the task surface renders: how a task is addressed, and what
// its priority and grouping axes are called.
//
// `taskRef` is the single place a task's display identifier is built. It is
// the integer primary key today because that is what `regin task add`, the
// notifications and every existing deep link already carry; routing every
// call site through here is what would make a project-prefixed key (ENG-42) a
// one-function change rather than a rewrite.

import { formatter } from '../i18n/active.js'
import { localDay, parseUtc } from './time.js'

// `label` is a getter so every consumer of these tables renders through the
// active locale without each one learning `labelKey`.
function labelled(entry) {
  return Object.defineProperty(entry, 'label', {
    get() { return formatter().t(this.labelKey) },
    enumerable: true,
  })
}

export function taskRef(task) {
  return task?.id == null ? '' : `#${task.id}`
}

export const PRIORITIES = [
  { value: 'urgent', labelKey: 'pipeline.task_meta.priority.urgent', bars: 4, tone: 'danger' },
  { value: 'high', labelKey: 'pipeline.task_meta.priority.high', bars: 3, tone: 'warning' },
  { value: 'medium', labelKey: 'pipeline.task_meta.priority.medium', bars: 2, tone: 'info' },
  { value: 'low', labelKey: 'pipeline.task_meta.priority.low', bars: 1, tone: 'muted' },
  { value: 'none', labelKey: 'pipeline.task_meta.priority.none', bars: 0, tone: 'faint' },
].map(labelled)

const PRIORITY_BY_VALUE = Object.fromEntries(
  PRIORITIES.map(p => [p.value, p]),
)

export function priorityMeta(value) {
  return PRIORITY_BY_VALUE[value] || PRIORITY_BY_VALUE.none
}

export const STATUS_FILTERS = [
  { key: '', labelKey: 'pipeline.task_meta.status_filter.all' },
  { key: 'idea', labelKey: 'pipeline.task_meta.status_filter.idea' },
  { key: 'armed', labelKey: 'pipeline.task_meta.status_filter.armed' },
  { key: 'running', labelKey: 'pipeline.task_meta.status_filter.running' },
  { key: 'done', labelKey: 'pipeline.task_meta.status_filter.done' },
  { key: 'failed', labelKey: 'pipeline.task_meta.status_filter.failed' },
  { key: 'archived', labelKey: 'pipeline.task_meta.status_filter.archived' },
].map(labelled)

// `lib/tasks/query.py::SORT_KEYS`. The URL carries `key:dir`.
export const SORT_KEYS = [
  { value: 'created', labelKey: 'pipeline.task_meta.sort.created' },
  { value: 'updated', labelKey: 'pipeline.task_meta.sort.updated' },
  { value: 'priority', labelKey: 'pipeline.task_meta.sort.priority' },
].map(labelled)

export const GROUPS = [
  { value: 'next_step', labelKey: 'pipeline.task_meta.group.next_step' },
  { value: 'none', labelKey: 'pipeline.task_meta.group.none' },
  { value: 'status', labelKey: 'pipeline.task_meta.group.status' },
  { value: 'priority', labelKey: 'pipeline.task_meta.group.priority' },
  { value: 'project', labelKey: 'pipeline.task_meta.group.project' },
].map(labelled)

const BACKLOG = labelled({ key: 'none', labelKey: 'pipeline.task_meta.no_project' })

// The archived count is honest — it is the true size of the archive — so the
// group has to be suppressed here rather than by reading 0. Archived is a
// separate world: it appears when someone asks for it, not because it is
// non-empty.
function statusGroups(counts, filters) {
  const wanted = filters.include_archived || filters.status === 'archived'
  return STATUS_FILTERS
    .filter(s => s.key && (wanted || s.key !== 'archived'))
    .map(s => ({ key: s.key, label: s.label, labelKey: s.labelKey, param: 'status',
                 count: counts?.by_status?.[s.key] || 0 }))
}

function priorityGroups(counts) {
  return PRIORITIES.map(p => ({ key: p.value, label: p.label, labelKey: p.labelKey,
                                param: 'priority',
                                count: counts?.by_priority?.[p.value] || 0 }))
}

function projectGroups(counts, projects) {
  const named = (projects || []).map(p => ({
    key: String(p.id), label: p.name, param: 'project_id',
    count: counts?.by_project?.[String(p.id)] || 0,
  }))
  return [...named, { key: BACKLOG.key, label: BACKLOG.label, labelKey: BACKLOG.labelKey,
                      param: 'project_id',
                      count: counts?.by_project?.none || 0 }]
}

const BY_GROUP = {
  status: (counts, projects, filters) => statusGroups(counts, filters),
  priority: (counts) => priorityGroups(counts),
  project: (counts, projects) => projectGroups(counts, projects),
}

/**
 * The group headers to render, in display order, each with the server-side
 * count of what it would show and the query param that scopes its own feed.
 *
 * Built from `counts` rather than from the loaded rows: a header counted over
 * one 50-row page reports the size of the page, not of the group, and a
 * collapsed group would report zero.
 *
 * `filters` narrows the headers to the axis's own active filter. The counts
 * are deliberately blind to it — each header reports what it WOULD show — but
 * rendering them all while that filter is set puts two contradictory claims
 * about scope on one screen: a chip reading "Ideas" above a Done group full
 * of rows.
 */
export function groupsFor(groupBy, counts, projects, filters = {}) {
  const build = BY_GROUP[groupBy]
  if (!build) return []
  const groups = build(counts, projects, filters)
  if (!groups.length) return []
  const active = { status: filters.status, priority: filters.priority,
                   project_id: filters.project_id }[groups[0].param]
  if (!active) return groups
  const wanted = String(active).split(',')
  return groups.filter(g => wanted.includes(g.key))
}

/**
 * A priority set as a chip reads it. Full: "High, Urgent" — least urgent
 * first, as the prototype writes it. Compact (the phone's chip row): a set
 * that is "this level and everything above it" reads "High+".
 */
export function priorityChipLabel(value, { compact = false } = {}) {
  const wanted = String(value || '').split(',').filter(Boolean)
  const picked = PRIORITIES.filter(p => wanted.includes(p.value))
  const top = PRIORITIES.slice(0, picked.length)
  if (compact && picked.length > 1 && top.every((p, i) => p === picked[i])) {
    return formatter().t('pipeline.task_meta.priority_and_above', { label: picked[picked.length - 1].label })
  }
  return picked.map(p => p.label).reverse().join(formatter().t('pipeline.task_meta.list_separator'))
}

/** "Sep 25" — the day column of a task row. */
export function taskDay(iso) {
  return iso ? localDay(iso) : ''
}

/** "12m" / "3h" / "2d" since a run started, read once at render. */
export function liveFor(iso) {
  const d = parseUtc(iso)
  if (!d) return ''
  const mins = Math.max(0, Math.floor((Date.now() - d.valueOf()) / 60000))
  const { t } = formatter()
  if (mins < 60) return t('common.time.unit.minute', { n: mins })
  const hours = Math.floor(mins / 60)
  return hours < 24 ? t('common.time.unit.hour', { n: hours })
    : t('common.time.unit.day', { n: Math.floor(hours / 24) })
}

/** "#38 Span search facets · step 4 of 7" | "… · attempt 2" | "No feature". */
export function taskSub(task) {
  const { t } = formatter()
  const feature = task.feature_id == null ? t('pipeline.task_meta.no_feature')
    : `#${task.feature_id} ${task.feature_title || ''}`.trim()
  if (task.live?.attempt) return t('pipeline.task_meta.sub_attempt', { feature, n: task.live.attempt })
  if (task.step && task.step.of > 1) {
    return t('pipeline.task_meta.sub_step', { feature, n: task.step.n, of: task.step.of })
  }
  return feature
}

/** "waits on #408 (running)" — the running note only when it is. */
export function waitsLabel(task) {
  const w = task.waits_on
  if (!w) return ''
  const { t } = formatter()
  return w.status === 'running' ? t('pipeline.task_meta.waits_on_running', { id: w.id })
    : t('pipeline.task_meta.waits_on', { id: w.id })
}

// The pipeline theme glyph (`<PlGlyph kind>`) that heads a group or column.
// Armed has no glyph of its own: an armed task is one that is ready to run.
const STATUS_GLYPH = { idea: 'task.idea', armed: 'task.ready', queued: 'task.ready',
                       running: 'task.running', failed: 'task.failed', done: 'task.done' }
const NEXT_STEP_GLYPH = { ready: 'task.ready', running: 'task.running', blocked: 'task.blocked',
                          failed: 'task.failed', ideas: 'task.idea', done: 'task.done' }

export function statusGlyph(status) {
  return STATUS_GLYPH[status] || 'task.idea'
}

export function groupGlyph(group) {
  if (group.param === 'status') return statusGlyph(group.key)
  if (group.param === 'priority') return `priority.${group.key}`
  return group.key === BACKLOG.key ? 'project.none' : 'project'
}

export function nextStepGlyph(key) {
  return NEXT_STEP_GLYPH[key] || 'task.ready'
}

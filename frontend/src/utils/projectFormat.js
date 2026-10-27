// The derived project status, as `lib/pipeline/projects.py::status_of` decides
// it. Labels only — the decision lives server-side, once. Values are message
// keys; render them through t().
export const STATUS_LABEL = {
  // Linear's word for a project with nothing in flight. Not "No features":
  // a project whose features were all abandoned still lists them.
  empty: 'pipeline.project_format.status.empty',
  planned: 'pipeline.project_format.status.planned',
  in_progress: 'pipeline.project_format.status.in_progress',
  completed: 'pipeline.project_format.status.completed',
}

export const STATUS_COLOR = {
  empty: 'gray', planned: 'purple', in_progress: 'blue', completed: 'green',
}

// Left to right, the order a feature walks. Abandoned is off the bar: it is
// not part of `live`, so drawing it would make the segments outgrow the total.
export const BAR_STAGES = ['shipped', 'escaped', 'building', 'spec']

export function projectName(t, p) {
  if (!p) return ''
  if (p.scope === 'none') return t('pipeline.project_format.no_project')
  return p.name || t('pipeline.project_format.project_fallback', { id: p.id })
}

export function percent(progress) {
  if (!progress?.live) return null
  return Math.round((100 * progress.done) / progress.live)
}

// Tasks still to do: everything not `done` or `archived`. A `failed` task is
// open — it has not delivered, and re-arming it is the next move.
const SETTLED = new Set(['done', 'archived'])
export function openTasks(tasks) {
  return Object.entries(tasks?.by_status || {})
    .filter(([status]) => !SETTLED.has(status))
    .reduce((n, [, count]) => n + count, 0)
}

export function scopedLink(path, scope) {
  return { path, query: { project: scope } }
}

export const OPEN_TASKS_HINT = 'pipeline.project_format.open_tasks_hint'

// `lib/features/archive.py::ARCHIVE_FILTERS`, and the `hide` default every
// default list reads under.
import { formatter } from '../i18n/active.js'

export const ARCHIVE_DEFAULT = 'hide'

export const ARCHIVE_OPTIONS = ['hide', 'only', 'show'].map(value => Object.defineProperty(
  { value }, 'label', {
    get() { return formatter().t(`pipeline.feature_archive.filter.${value}`) },
    enumerable: true,
  }))

// A running task and its open run are one thing to stop, so the run's
// blocker rides on its task's row instead of standing as a second row.
export function foldRunsIntoTasks(blockers) {
  const tasks = new Map(blockers.filter(b => b.kind === 'task').map(b => [b.id, { ...b }]))
  const out = []
  for (const b of blockers) {
    const owner = b.kind === 'run' && b.task_id != null ? tasks.get(String(b.task_id)) : null
    if (owner) owner.reason = `${owner.reason} · ${b.reason}`
    else out.push(b.kind === 'task' ? tasks.get(b.id) : b)
  }
  return out
}

import api from '../api'
import { formatter } from '../i18n/active.js'
import { useConfirm } from './useConfirm.js'
import { useFlash } from './useFlash.js'
import { useTaskExec } from './useTaskExec.js'
import { taskTitle } from '../utils/taskTitle.js'

/**
 * useTaskVerbs — every R4a task verb behind one `act(verb, task)`.
 *
 * Which verbs a row offers is the server's (`task.action`, `task.menu`,
 * `lib/tasks/verbs.py`); this only carries each one out, through the same
 * route the API exposes. A refusal lands in `refusals` keyed by task, so the
 * surface renders it beside the control through `TaskRefusal` rather than
 * flashing it away.
 *
 * `openSheet(kind, task)` is the host's: arm, edit and deps are sheets the
 * host owns. `VERB_LABELS` holds message keys; render them through t().
 */
export const VERB_LABELS = {
  arm: 'pipeline.task_verbs.label.arm',
  disarm: 'pipeline.task_verbs.label.disarm',
  edit: 'pipeline.task_verbs.label.edit',
  deps: 'pipeline.task_verbs.label.deps',
  mark_done: 'pipeline.task_verbs.label.mark_done',
  reopen: 'pipeline.task_verbs.label.reopen',
  archive: 'pipeline.task_verbs.label.archive',
  restore: 'pipeline.task_verbs.label.restore',
  delete: 'pipeline.task_verbs.label.delete',
  interrupt: 'pipeline.task_verbs.label.interrupt',
}

const SHEETS = new Set(['arm', 'edit', 'deps'])
const RUNS = { run: 'run', retry: 'run', interrupt: 'interrupt' }
const STATUS_MOVES = { reopen: 'idea', archive: 'archived', restore: 'idea' }

function name(task) {
  return formatter().t('pipeline.task_verbs.task_name', { id: task.id, title: taskTitle(task) })
}

export function useTaskVerbs(reload, { openSheet = () => {} } = {}) {
  const exec = useTaskExec(reload)
  const { confirm } = useConfirm()
  const { flash } = useFlash()

  async function write(task, call, done) {
    exec.busyId.value = task.id
    const result = await call()
    exec.busyId.value = null
    if (result.ok === false) {
      exec.refusals.value = {
        ...exec.refusals.value,
        [task.id]: { message: result.msg || formatter().t('pipeline.task_verbs.refused'),
                     blocking: result.body?.blocking || [] },
      }
      return false
    }
    exec.clearRefusal(task.id)
    if (done) flash(done, 'success')
    await reload()
    return true
  }

  async function stop(task) {
    const { t } = formatter()
    const ok = await confirm(t('pipeline.task_verbs.stop_title'),
      t('pipeline.task_verbs.stop_body', { name: name(task) }), true)
    if (ok) await exec.control(task, 'stop')
  }

  async function markDone(task) {
    const { t } = formatter()
    const open = task.fixes_open_defects || []
    const list = open.map(d => `#${d}`).join(', ')
    const note = open.length
      ? `\n\n${t('pipeline.task_verbs.mark_done_fixes_note', { list }, open.length)}` : ''
    const ok = await confirm(t('pipeline.task_verbs.mark_done_title'),
      `${t('pipeline.task_verbs.mark_done_body', { name: name(task) })}${note}`, false,
      { links: open.map(d => ({ to: `/defects/${d}`, label: t('pipeline.task_verbs.defect_link', { id: d }) })) })
    if (!ok) return
    await write(task, () => api.patch(`/tasks/${task.id}`, { status: 'done' }),
      t('pipeline.task_verbs.marked_done', { id: task.id }))
  }

  async function remove(task) {
    const { t } = formatter()
    const ok = await confirm(t('pipeline.task_verbs.delete_title'),
      t('pipeline.task_verbs.delete_body', { name: name(task) }), true)
    if (ok) await write(task, () => api.del(`/tasks/${task.id}`), t('pipeline.task_verbs.deleted'))
  }

  async function act(verb, task) {
    if (SHEETS.has(verb)) return openSheet(verb, task)
    if (RUNS[verb]) return exec.control(task, RUNS[verb])
    if (STATUS_MOVES[verb]) {
      return write(task, () => api.patch(`/tasks/${task.id}`, { status: STATUS_MOVES[verb] }))
    }
    if (verb === 'stop') return stop(task)
    if (verb === 'disarm') {
      return write(task, () => api.post(`/tasks/${task.id}/disarm`),
        formatter().t('pipeline.task_verbs.disarmed', { id: task.id }))
    }
    if (verb === 'mark_done') return markDone(task)
    if (verb === 'delete') return remove(task)
    return undefined
  }

  return { ...exec, act }
}

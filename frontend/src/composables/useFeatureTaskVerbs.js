import { ref } from 'vue'
import api from '../api'
import { formatter } from '../i18n/active.js'
import { useConfirm } from './useConfirm.js'
import { taskTitle } from '../utils/taskTitle.js'

/**
 * The workbench's task-row verbs (feature #185): what each row's ⋯ menu and
 * the selection bar carry out, through endpoints that already exist.
 *
 * Arming goes through the task page's own arm sheet — one per task, in turn,
 * for a selection — so the browser keeps a single writer of execution
 * parameters. A refusal stays on its row (`refusals[id]`), never a toast.
 */

/** Whether the server offers `arm` for this row, as its primary or in its menu. */
export function offersArm(task) {
  return task.action === 'arm' || (task.menu || []).includes('arm')
}

/** The one live session a running row can open; null until it has announced itself. */
export function liveTrace(task) {
  return task.status === 'running' ? task.live?.trace_id || null : null
}

function named(task) {
  return formatter().t('pipeline.task_verbs.task_name', { id: task.id, title: taskTitle(task) })
}

export function useFeatureTaskVerbs(featureId, changed, { armed = () => {} } = {}) {
  const { confirm } = useConfirm()
  const refusals = ref({})
  const busy = ref(false)
  const sheet = ref(null)
  const moving = ref(null)
  let armQueue = []

  function refuse(id, message) {
    refusals.value = { ...refusals.value, [id]: message }
  }
  function clear(id) {
    if (!(id in refusals.value)) return
    const { [id]: _, ...rest } = refusals.value
    refusals.value = rest
  }

  /** Forget reasons for rows the list no longer holds. */
  function prune(present) {
    const kept = Object.entries(refusals.value).filter(([id]) => present.has(Number(id)))
    if (kept.length !== Object.keys(refusals.value).length) refusals.value = Object.fromEntries(kept)
  }

  async function patchEach(tasks, featureTo) {
    busy.value = true
    let wrote = 0
    for (const task of tasks) {
      let result
      try {
        result = await api.patch(`/tasks/${task.id}`, { feature_id: featureTo })
      } catch (e) {
        result = { ok: false, msg: e?.message || String(e) }
      }
      if (result?.ok === false) {
        refuse(task.id, result.msg || formatter().t('misc.feature_task_verbs.refused'))
      } else {
        clear(task.id)
        wrote += 1
      }
    }
    busy.value = false
    if (wrote) await changed()
    return wrote
  }

  async function detach(task) {
    const { t } = formatter()
    const ok = await confirm(t('misc.feature_task_verbs.detach_title'),
      t('misc.feature_task_verbs.detach_body', { name: named(task), feature: featureId() }), true)
    if (ok) await patchEach([task], null)
  }

  function startMove(tasks) {
    moving.value = tasks
  }

  async function moveTo(feature) {
    const tasks = moving.value || []
    moving.value = null
    if (!tasks.length || feature.id === featureId()) return 0
    const { t } = formatter()
    const target = t('misc.feature_task_verbs.feature_name', { id: feature.id, title: feature.title })
    const body = tasks.length === 1
      ? t('misc.feature_task_verbs.move_body_one', { name: named(tasks[0]), target })
      : t('misc.feature_task_verbs.move_body_many', { n: tasks.length, target })
    const ok = await confirm(t('misc.feature_task_verbs.move_title'), body, true)
    return ok ? patchEach(tasks, feature.id) : 0
  }

  function nextArm() {
    const task = armQueue.shift()
    sheet.value = task ? { kind: 'arm', task } : null
  }

  async function armMany(tasks) {
    const { t } = formatter()
    const ok = await confirm(t('misc.feature_task_verbs.arm_many_title', { n: tasks.length }),
      t('misc.feature_task_verbs.arm_many_body', { n: tasks.length }), false)
    if (!ok) return false
    armQueue = [...tasks]
    nextArm()
    return true
  }

  // An armed sheet advances the queue; a closed one ends it — the operator
  // stopped there, and the rest stay as they were.
  async function sheetDone() {
    const done = sheet.value
    if (done) clear(done.task.id)
    if (done?.kind === 'arm') armed(done.task.id)
    nextArm()
    await changed()
  }
  function sheetClosed() {
    armQueue = []
    sheet.value = null
  }

  function act(verb, task) {
    if (verb === 'arm' || verb === 'deps') {
      armQueue = []
      sheet.value = { kind: verb, task }
    } else if (verb === 'move') startMove([task])
    else if (verb === 'detach') return detach(task)
    return undefined
  }

  return { refusals, busy, sheet, moving, act, armMany, startMove, moveTo, sheetDone, sheetClosed, prune }
}

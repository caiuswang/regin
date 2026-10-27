import { ref } from 'vue'
import api from '../api'
import { useFlash } from './useFlash.js'
import { formatter } from '../i18n/active.js'

/**
 * useTaskExec — the three control routes a task row offers (`run`, `stop`,
 * `interrupt`) plus the liveness a `running` row cannot answer on its own.
 *
 * A refusal is kept per task rather than flashed away: a `409` from `run`
 * carries the ids of the dependencies still blocking it, and those belong
 * next to the button that was pressed, as links, for as long as they are true.
 *
 * `syncLiveness` merges the row's claim with the server's `live` flag, which
 * is the whole point of `/runs`: `status == 'running'` outlives the process
 * that wrote it, so a runner killed with its server would otherwise render as
 * a live agent forever. It is called after a load and after a mutation — never
 * on a timer.
 *
 * The map holds ANSWERS, and only about the tasks it was asked for: a missing
 * entry means "not asked yet", never "dead". Both distinctions are load-bearing
 * — the grouped list calls this once per group, so a whole-map replacement lets
 * a group holding no running row erase another group's answers, and a row that
 * renders before its answer arrives would accuse a live agent of being gone.
 */
export function useTaskExec(reload) {
  const { flash } = useFlash()
  const refusals = ref({})
  const liveness = ref({})
  const busyId = ref(null)

  function clearRefusal(id) {
    if (!(id in refusals.value)) return
    const next = { ...refusals.value }
    delete next[id]
    refusals.value = next
  }

  // A capacity refusal keeps its slot list current as holders are closed from
  // it: once one is gone the list no longer reads full and Run comes back —
  // without re-running, since the operator pressed Run before the slot freed.
  function releaseSlot(id, traceId) {
    const refusal = refusals.value[id]
    if (!refusal?.slots) return
    const holders = refusal.slots.holders.filter(h => h.trace_id !== traceId)
    refusals.value = {
      ...refusals.value,
      [id]: { ...refusal, slots: { ...refusal.slots, holders, used: holders.length } },
    }
  }

  // A session closed from any slot list on the page frees the slot for every
  // capacity refusal that named it, not only the one it was clicked in.
  function releaseTrace(traceId) {
    for (const [id, refusal] of Object.entries(refusals.value)) {
      if (refusal.slots?.holders.some(h => h.trace_id === traceId)) releaseSlot(id, traceId)
    }
  }

  function refuse(id, result) {
    const slots = result.body?.slots || null
    refusals.value = {
      ...refusals.value,
      [id]: {
        message: result.msg || formatter().t('pipeline.use_task_exec.refused'),
        blocking: result.body?.blocking || [],
        slots,
        release: slots ? releaseTrace : undefined,
      },
    }
  }

  async function answerFor(id) {
    try {
      const data = await api.get(`/tasks/${id}/runs`)
      return { live: !!(data.runs || [])[0]?.live }
    } catch {
      // A row whose history cannot be read is left unannotated rather than
      // claimed dead: not knowing is not evidence the process is gone.
      return null
    }
  }

  async function syncLiveness(tasks) {
    const asked = tasks || []
    const answers = await Promise.all(
      asked.filter(t => t.status === 'running')
        .map(async t => [t.id, await answerFor(t.id)]))
    const next = { ...liveness.value }
    for (const t of asked) delete next[t.id]
    for (const [id, answer] of answers) {
      if (answer) next[id] = answer
    }
    liveness.value = next
  }

  async function control(task, action) {
    busyId.value = task.id
    const result = await api.post(`/tasks/${task.id}/${action}`)
    busyId.value = null
    if (result.ok === false) {
      refuse(task.id, result)
      return false
    }
    clearRefusal(task.id)
    const { t } = formatter()
    const link = { to: `/tasks/${task.id}`, label: `#${task.id}` }
    if (action === 'run') {
      const attempt = result.run?.attempt
      const traceId = result.run?.trace_id
      flash(attempt
        ? t('pipeline.use_task_exec.attempt_started', { attempt, id: task.id })
        : t('pipeline.use_task_exec.started', { id: task.id }),
        'success', { link: { to: traceId ? `/trace/sessions/${traceId}` : `/tasks/${task.id}`,
                             label: t('pipeline.use_task_exec.watch') } })
    } else if (result.delivered === false) {
      flash(result.detail || t(`pipeline.use_task_exec.not_taken.${action}`), 'error', { link })
    } else {
      flash(t(action === 'stop' ? 'pipeline.use_task_exec.stopped' : 'pipeline.use_task_exec.interrupted',
        { id: task.id }), 'success', { link })
    }
    await reload()
    return true
  }

  return { refusals, liveness, busyId, control, clearRefusal, releaseTrace, syncLiveness }
}

// The confirm copy for a feature's lifecycle verbs. Every fact in it is the
// server's (`ship_check`, the stage): this file words them, it decides nothing.
import { formatter } from '../i18n/active.js'

function list(labelKey, rows, word) {
  if (!rows?.length) return null
  return formatter().t(labelKey, { list: rows.map(r => `#${r.id} ${word(r)}`).join(', ') })
}

function statusWord(status) {
  const { t, te } = formatter()
  const key = `pipeline.task_status.${status}`
  return te(key) ? t(key) : status
}

export function shipMessage(title, check) {
  const lines = [
    ...(check?.warnings || []),
    list('pipeline.feature_confirm.open_tasks', check?.open_tasks, task => `(${statusWord(task.status)})`),
    list('pipeline.feature_confirm.open_defects', check?.open_defects, d => `(${(d.symptom || '').slice(0, 60)})`),
  ].filter(Boolean)
  const body = lines.length ? lines.join('\n') : formatter().t('pipeline.feature_confirm.no_open')
  return formatter().t('pipeline.feature_confirm.ship', { title, body })
}

export function reopenMessage(title, stage) {
  return stage === 'abandoned'
    ? formatter().t('pipeline.feature_confirm.reopen_abandoned', { title })
    : formatter().t('pipeline.feature_confirm.reopen', { title })
}

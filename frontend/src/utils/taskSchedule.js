// What a task's schedule says on a row, a card or a lane node — and the
// request bodies the detail card and the bulk bar send. One home, so every
// surface reads "waiting for its window" off the same rule.
import { formatter } from '../i18n/active.js'
import { parseUtc } from './time.js'

const t = (key, params) => formatter().t(key, params)

// `label` is a getter so a table read at render time follows the active locale.
function labelled(entry) {
  return Object.defineProperty(entry, 'label', {
    get() { return t(this.labelKey) },
    enumerable: true,
  })
}

/** "in 12m" / "in 3h" / "in 2d" until an ISO moment; "now" once it passed. */
export function untilLabel(iso, now = Date.now()) {
  const d = parseUtc(iso)
  if (!d) return ''
  const mins = Math.round((d.valueOf() - now) / 60000)
  if (mins <= 0) return t('pipeline.task_schedule.until.now')
  if (mins < 60) return t('pipeline.task_schedule.until.minutes', { n: mins })
  const hours = Math.round(mins / 60)
  return hours < 48
    ? t('pipeline.task_schedule.until.hours', { n: hours })
    : t('pipeline.task_schedule.until.days', { n: Math.round(hours / 24) })
}

const GATES = ['at', 'window']

/** Armed, unblocked, and held only by a shut gate. */
export function waitingOnGate(task) {
  const s = task?.schedule
  return Boolean(s && s.enabled && GATES.includes(s.kind) && !s.gate_open
    && task.status === 'armed' && !(task.blocked_by || []).length)
}

/** `{ label, tone, title }` for the row chip, or null for no schedule.
 *  `compact` is the lane node: fixed width, so the countdown rides alone —
 *  the prefix is what has to give, never the "how long until". */
export function scheduleChip(task, compact = false) {
  const s = task?.schedule
  if (!s) return null
  if (!s.enabled) return { label: t('pipeline.task_schedule.chip.off'), tone: 'muted', title: s.summary }
  const countdown = untilLabel(s.next_fire_at)
  if (waitingOnGate(task)) {
    const label = compact ? countdown : t('pipeline.task_schedule.chip.starts', { countdown })
    return { label, tone: 'warn', title: s.summary }
  }
  if (s.kind === 'cron') {
    const label = compact ? (countdown || '—') : t('pipeline.task_schedule.chip.repeats', { countdown: countdown || '—' })
    return { label, tone: 'info', title: s.summary }
  }
  return { label: t(s.kind === 'at' ? 'pipeline.task_schedule.chip.scheduled' : 'pipeline.task_schedule.chip.window'), tone: 'info', title: s.summary }
}

export const NIGHT_WINDOW = { kind: 'window', window_start: '22:00', window_end: '06:00' }

export const MODES = [
  { value: 'once', labelKey: 'pipeline.task_schedule.mode.once' },
  { value: 'repeat', labelKey: 'pipeline.task_schedule.mode.repeat' },
  { value: 'window', labelKey: 'pipeline.task_schedule.mode.window' },
].map(labelled)

export const FREQUENCIES = [
  { value: 'hourly', labelKey: 'pipeline.task_schedule.freq.hourly' },
  { value: 'daily', labelKey: 'pipeline.task_schedule.freq.daily' },
  { value: 'weekdays', labelKey: 'pipeline.task_schedule.freq.weekdays' },
  { value: 'weekly', labelKey: 'pipeline.task_schedule.freq.weekly' },
  { value: 'custom', labelKey: 'pipeline.task_schedule.freq.custom' },
].map(labelled)

// Cron day-of-week numbers, in the order a week reads.
export const WEEKDAYS = [1, 2, 3, 4, 5, 6, 0]
  .map(value => labelled({ value, labelKey: `pipeline.task_schedule.weekday.${value}` }))

export function browserTz() {
  try { return Intl.DateTimeFormat().resolvedOptions().timeZone || '' } catch { return '' }
}

export function timeZones(current) {
  let zones = []
  try { zones = Intl.supportedValuesOf('timeZone') } catch { zones = [] }
  if (!zones.includes('UTC')) zones = ['UTC', ...zones]
  if (current && !zones.includes(current)) zones = [current, ...zones]
  return zones
}

const pad = n => String(n).padStart(2, '0')
const hhmm = d => `${pad(d.getHours())}:${pad(d.getMinutes())}`
const ymd = d => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`

/** The cron expression a Repeat draft stands for. */
export function cronFromDraft(draft) {
  if (draft.freq === 'custom') return draft.cron_expr
  const [h, m] = (draft.repeat_time || '09:00').split(':').map(Number)
  if (draft.freq === 'hourly') return `${Number(draft.minute) || 0} * * * *`
  if (draft.freq === 'daily') return `${m} ${h} * * *`
  if (draft.freq === 'weekdays') return `${m} ${h} * * 1-5`
  const days = [...(draft.days || [])].sort((a, b) => a - b)
  return `${m} ${h} * * ${days.length ? days.join(',') : '*'}`
}

/** A saved cron expression read back into the builder; anything the builder
 *  cannot express stays as Custom so it is never silently rewritten. */
export function repeatFromCron(expr) {
  const parts = String(expr || '').trim().split(/\s+/)
  const custom = { freq: 'custom', cron_expr: expr }
  if (parts.length !== 5) return custom
  const [min, hour, dom, mon, dow] = parts
  const num = v => /^\d+$/.test(v)
  if (dom !== '*' || mon !== '*' || !num(min)) return custom
  if (hour === '*' && dow === '*') return { freq: 'hourly', minute: Number(min) }
  if (!num(hour)) return custom
  const repeat_time = `${pad(hour)}:${pad(min)}`
  if (dow === '*') return { freq: 'daily', repeat_time }
  if (dow === '1-5') return { freq: 'weekdays', repeat_time }
  if (/^\d(,\d)*$/.test(dow)) {
    return { freq: 'weekly', repeat_time, days: dow.split(',').map(d => Number(d) % 7) }
  }
  return custom
}

/** The PUT/preview body for a draft. */
export function scheduleBody(draft) {
  const base = { tz: draft.tz || undefined, enabled: draft.enabled }
  if (draft.mode === 'once') {
    // The inputs are the viewer's wall clock; sent as UTC so `tz` cannot
    // re-interpret them.
    const d = new Date(`${draft.date}T${draft.time}`)
    return { ...base, kind: 'at', run_at: Number.isNaN(d.valueOf()) ? '' : d.toISOString() }
  }
  if (draft.mode === 'window') {
    return { ...base, kind: 'window', window_start: draft.window_start, window_end: draft.window_end }
  }
  return { ...base, kind: 'cron', cron_expr: cronFromDraft(draft) }
}

/** Quick picks for a one-off start, as { date, time } in the viewer's zone. */
export function oncePresets(now = new Date()) {
  const inHour = new Date(now.valueOf() + 60 * 60000)
  inHour.setMinutes(Math.ceil(inHour.getMinutes() / 5) * 5, 0, 0)
  const tonight = new Date(now)
  tonight.setHours(22, 0, 0, 0)
  if (tonight <= now) tonight.setDate(tonight.getDate() + 1)
  const tomorrow = new Date(now)
  tomorrow.setDate(tomorrow.getDate() + 1)
  tomorrow.setHours(9, 0, 0, 0)
  const night = tonight.getDate() === now.getDate() ? 'tonight' : 'tomorrow_night'
  return [
    { key: 'in_hour', at: inHour },
    { key: night, at: tonight },
    { key: 'tomorrow_morning', at: tomorrow },
  ].map(p => labelled({
    labelKey: `pipeline.task_schedule.preset.${p.key}`, date: ymd(p.at), time: hhmm(p.at),
  }))
}

/** A draft seeded from the saved schedule, or a one-off start an hour out. */
export function draftFrom(saved, now = new Date()) {
  const soon = oncePresets(now)[0]
  // A one-off that already fired seeds a fresh time, not a past one the
  // server would refuse.
  const past = saved?.run_at ? parseUtc(saved.run_at) : null
  const runAt = past && past > now ? past : null
  const mode = { at: 'once', window: 'window', cron: 'repeat' }[saved?.kind] || 'once'
  return {
    mode,
    date: runAt ? ymd(runAt) : soon.date,
    time: runAt ? hhmm(runAt) : soon.time,
    freq: 'daily',
    repeat_time: '09:00',
    minute: 0,
    days: [1],
    cron_expr: '0 9 * * *',
    ...(saved?.cron_expr ? repeatFromCron(saved.cron_expr) : {}),
    window_start: saved?.window_start || NIGHT_WINDOW.window_start,
    window_end: saved?.window_end || NIGHT_WINDOW.window_end,
    tz: saved?.tz || browserTz(),
    enabled: saved ? Boolean(saved.enabled) : true,
  }
}

/** One plain sentence for a saved schedule: "Runs once on Oct 24, 09:00". */
export function describe(saved, stamp) {
  if (!saved) return ''
  const tz = saved.tz
  if (saved.kind === 'at') return t('pipeline.task_schedule.describe.once', { when: stamp(saved.run_at) })
  if (saved.kind === 'window') {
    return t('pipeline.task_schedule.describe.window', { start: saved.window_start, end: saved.window_end, tz })
  }
  const r = repeatFromCron(saved.cron_expr)
  const time = r.repeat_time
  if (r.freq === 'hourly') return t('pipeline.task_schedule.describe.hourly', { minute: pad(r.minute) })
  if (r.freq === 'daily') return t('pipeline.task_schedule.describe.daily', { time, tz })
  if (r.freq === 'weekdays') return t('pipeline.task_schedule.describe.weekdays', { time, tz })
  if (r.freq === 'weekly') {
    const days = r.days.map(d => t(`pipeline.task_schedule.weekday.${d}`))
      .join(t('pipeline.task_schedule.describe.day_separator'))
    return t('pipeline.task_schedule.describe.weekly', { days, time, tz })
  }
  return t('pipeline.task_schedule.describe.cron', { expr: saved.cron_expr, tz })
}

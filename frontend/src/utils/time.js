// The one place dates, ages and durations become text, in the active UI
// locale. Parsing stays with the caller: Pipeline stamps are UTC written
// without a zone (`parseUtc`), session stamps are naive host-local and must be
// aged against the server clock (`serverAgeMs`), so a formatter that guessed
// would be wrong for one of them. Hand these a Date, an epoch ms, or — for the
// UTC case — the raw stamp.
import { formatter } from '../i18n/active.js'
import { parseLocalIso } from './sessionActivity.js'

const ZONED = /(?:[zZ]|[+-]\d\d:?\d\d)$/

/** A server stamp as a Date; a zone-less one is UTC. */
export function parseUtc(iso) {
  if (!iso) return null
  const text = String(iso).trim().replace(' ', 'T')
  const d = new Date(ZONED.test(text) ? text : `${text}Z`)
  return Number.isNaN(d.valueOf()) ? null : d
}

// `parse` reads a string stamp; a Date that comes back Invalid is "no date".
function toDate(ts, parse = parseUtc) {
  if (ts === null || ts === undefined || ts === '') return null
  const d = ts instanceof Date ? ts : typeof ts === 'number' ? new Date(ts) : parse(ts)
  return d && Number.isFinite(d.getTime()) ? d : null
}

// ── Absolute ────────────────────────────────────────────────────────────────

/** `format` is a key of i18n/formats.js `datetimeFormats`. */
export function fmtDate(ts, format = 'short', { empty = '', parse } = {}) {
  const d = toDate(ts, parse)
  return d ? formatter().d(d, format) : empty
}

/** "Sep 29" in the viewer's zone. */
export function localDay(iso) {
  return fmtDate(iso, 'day', { empty: '—' })
}

/** "Sep 29, 14:05" in the viewer's zone. */
export function localStamp(iso) {
  return fmtDate(iso, 'stamp', { empty: '—' })
}

/** A naive host-local stamp (spans, sessions, topics) as "Oct 27, 2026, 09:05". */
export function fmtLocalDateTime(iso, format = 'long', empty = '') {
  return fmtDate(iso, format, { empty, parse: parseLocalIso })
}

/** "2026-09-29 08:18 UTC" — the unambiguous reading, for a `title`. */
export function utcTitle(iso) {
  const d = parseUtc(iso)
  return d ? `${d.toISOString().slice(0, 16).replace('T', ' ')} UTC` : undefined
}

function isoDay(d) {
  const mo = String(d.getMonth() + 1).padStart(2, '0')
  const day = String(d.getDate()).padStart(2, '0')
  return `${d.getFullYear()}-${mo}-${day}`
}

// ── Relative ────────────────────────────────────────────────────────────────

const SECOND = 1000
const MINUTE = 60 * SECOND
const HOUR = 60 * MINUTE
const DAY = 24 * HOUR

const relativeFormats = new Map()

function relativeFormat(locale, style) {
  const key = `${locale}|${style}`
  if (!relativeFormats.has(key)) {
    relativeFormats.set(key, new Intl.RelativeTimeFormat(locale, { style, numeric: 'always' }))
  }
  return relativeFormats.get(key)
}

// Months are 30 days and years 12 of those: an age label is a bucket, not a
// calendar difference.
function ageBucket(ms, seconds) {
  const sec = Math.floor(ms / SECOND)
  if (sec < 60) return seconds ? ['second', sec] : null
  const min = Math.floor(sec / 60)
  if (min < 60) return ['minute', min]
  const hr = Math.floor(min / 60)
  if (hr < 24) return ['hour', hr]
  const day = Math.floor(hr / 24)
  if (day < 30) return ['day', day]
  const mo = Math.floor(day / 30)
  return mo < 12 ? ['month', mo] : ['year', Math.floor(mo / 12)]
}

/**
 * An age in ms as text. `style`: 'long' ("3 minutes ago"), 'narrow'
 * ("3m ago"), 'compact' ("3m", no suffix). Under a minute reads "just now"
 * unless `seconds`. A negative age is clock skew and also reads "just now".
 */
export function fmtAge(ms, { style = 'long', seconds = false, empty = '' } = {}) {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return empty
  const { t, locale } = formatter()
  const bucket = ms < 0 ? null : ageBucket(ms, seconds)
  if (!bucket) return t('common.time.just_now')
  const [unit, value] = bucket
  if (style === 'compact') return t(`common.time.unit.${unit}`, { n: value })
  return relativeFormat(locale.value, style).format(-value, unit)
}

/**
 * How long ago `ts` was, measured against `now`. Past `dateAfterDays` the
 * age gives way to the plain local date. `parse` reads a string stamp
 * (default `parseUtc`). Other options as `fmtAge`.
 */
export function fmtAgo(ts, { now = Date.now(), dateAfterDays = null, parse, ...opts } = {}) {
  const d = toDate(ts, parse)
  if (!d) return opts.empty ?? ''
  const ms = now - d.getTime()
  if (dateAfterDays !== null && ms >= dateAfterDays * DAY) return isoDay(d)
  return fmtAge(ms, opts)
}

/** The Active column's compact age: "2h", "1d", "just now"; "—" when unknown. */
export const AGO_COMPACT = Object.freeze({ style: 'compact', empty: '—' })

/** A session's server-anchored age (`serverAgeMs`): "45s ago", "3m ago"; "-" when unknown. */
export const AGO_SESSION = Object.freeze({ style: 'narrow', seconds: true, empty: '-' })

/** A naive host-local stamp as "3m ago" up to a week, then "2026-10-20". */
export const AGO_DATED = Object.freeze({ style: 'narrow', dateAfterDays: 7, parse: parseLocalIso })

// ── Durations ───────────────────────────────────────────────────────────────

const UNITS = [['day', DAY], ['hour', HOUR], ['minute', MINUTE], ['second', SECOND]]
const UNIT_INDEX = Object.fromEntries(UNITS.map(([u], i) => [u, i]))

const DURATION_BASE = {
  empty: '',
  zeroEmpty: true,      // 0 renders `empty` rather than "0s"
  largest: 'day',
  smallest: 'second',
  minLead: 'second',    // the output starts at this unit at the latest ("0m 05s")
  parts: 4,             // units shown, counted from the leading one
  pad: false,           // zero-pad every unit after the first
  sep: '',
  trim: true,           // drop trailing zero units
  round: false,         // round (not floor) to `smallest`
  ms: true,             // under a second: "450ms"
  decimals: null,       // (ms) => digits: a seconds-led value prints fractional
}

// The duration shapes the UI uses. A caller picks one by name, or spreads one
// and overrides a field (`{ ...DURATION.units, empty: '—' }`).
export const DURATION = Object.freeze({
  // A span: "450ms", "1.5s", "15s", "3m05s", "125m".
  span: { largest: 'minute', parts: 2, pad: true, decimals: ms => (ms < 10 * SECOND ? 1 : 0) },
  // Every unit down to seconds: "1d2h3m4s", "2h", "3m5s".
  units: { empty: '-' },
  // A ledger figure: "1h 05m", "3m 05s", "0m 00s".
  clock: { empty: '—', largest: 'hour', minLead: 'minute', parts: 2, pad: true, sep: ' ', trim: false, round: true, ms: false },
  // A session's run length to the minute: "0m", "14m", "1h 5m".
  coarse: { largest: 'hour', smallest: 'minute', minLead: 'minute', parts: 2, sep: ' ', trim: false, ms: false, zeroEmpty: false },
  // A live counter: "45s", "8m09s", "1h05m"; zero is "0s", not blank.
  elapsed: { largest: 'hour', parts: 2, pad: true, trim: false, ms: false, zeroEmpty: false },
})

function unitText(t, unit, n) {
  return t(`common.time.unit.${unit}`, { n })
}

function splitUnits(ms, o) {
  const window = UNITS.slice(UNIT_INDEX[o.largest], UNIT_INDEX[o.smallest] + 1)
  const step = window[window.length - 1][1]
  let rest = o.round ? Math.round(ms / step) * step : ms
  return window.map(([unit, size]) => {
    const value = Math.floor(rest / size)
    rest -= value * size
    return [unit, value]
  })
}

function pickUnits(values, o) {
  const latest = Math.max(0, values.findIndex(([u]) => u === o.minLead))
  const first = values.findIndex(([, v]) => v > 0)
  const lead = first === -1 || first > latest ? latest : first
  const picked = values.slice(lead, lead + o.parts)
  if (o.trim) while (picked.length > 1 && picked[picked.length - 1][1] === 0) picked.pop()
  return picked
}

// The input is a client-ticked whole-second count anchored to a span's start,
// so a long-running pending tool reads "8m09s", never "489s".
export function fmtElapsedSeconds(secs) {
  return Number.isFinite(secs) ? fmtDuration(secs * SECOND, 'elapsed') : ''
}

/** A duration that ended `ms` ago: "1h 5m ago". */
export function fmtDurationAgo(ms, shape = 'span') {
  const span = fmtDuration(ms, shape)
  return span && formatter().t('common.time.ago', { span })
}

/** A duration in ms as text; `shape` is a `DURATION` name or options object. */
export function fmtDuration(ms, shape = 'span') {
  const o = { ...DURATION_BASE, ...(typeof shape === 'string' ? DURATION[shape] : shape) }
  if (ms === null || ms === undefined || !Number.isFinite(ms) || ms < 0) return o.empty
  if (ms === 0 && o.zeroEmpty) return o.empty
  const { t } = formatter()
  if (o.ms && ms < SECOND) return unitText(t, 'millisecond', ms)
  const picked = pickUnits(splitUnits(ms, o), o)
  if (o.decimals && picked[0][0] === 'second') {
    return unitText(t, 'second', (ms / SECOND).toFixed(o.decimals(ms)))
  }
  return picked
    .map(([unit, value], i) => unitText(t, unit, i && o.pad ? String(value).padStart(2, '0') : value))
    .join(o.sep)
}

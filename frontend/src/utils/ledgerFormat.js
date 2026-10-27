// The rendering rules `lib/features/ledger.py` established, ported so the two
// surfaces agree character-for-character on the things that carry meaning:
// `none declared` is not `$0.00`, a gap name keeps its hyphen, and a stage
// nobody fetched wears no chip at all.

import { formatter } from '../i18n/active.js'
import { localDay, localStamp } from './time.js'

// TaskLinkCard.vue's map, shared rather than forked. It is deliberately NOT
// extended: `unknown` may never become a key here, because a missing stage
// that wears a chip reads as a stage somebody declared.
export const STAGE_COLOR = {
  spec: 'gray', building: 'blue', shipped: 'green', escaped: 'amber',
  // Taken down or dropped. Slate rather than red: it is a decision, not a
  // failure, and it costs no round.
  abandoned: 'slate',
}

const GAP_NAMES = ['no_usage_captured', 'model_unpriced', 'zero_duration', 'traceless_runs']

export const GAP_BLURB = Object.defineProperties({}, Object.fromEntries(GAP_NAMES.map(name => [name, {
  enumerable: true,
  get() { return formatter().t(`misc.ledger_format.gap_blurb.${name}`) },
}])))

export function money(value) {
  if (value === null || value === undefined) return formatter().t('misc.ledger_format.none_declared')
  return formatter().n(Number(value), 'usd')
}

export function percent(part, whole) {
  return whole ? formatter().n(part / whole, 'percent') : '—'
}

export function num(value) {
  return formatter().n(Number(value || 0))
}

export function gapList(gaps) {
  return Object.entries(gaps || {})
    .filter(([, count]) => count)
    .map(([name, count]) => ({
      name, count,
      label: GAP_NAMES.includes(name) ? formatter().t(`misc.ledger_format.gap_label.${name}`) : name.replace(/_/g, '-'),
      blurb: GAP_BLURB[name] || name,
    }))
}

export function gapTotal(gaps) {
  return gapList(gaps).reduce((n, g) => n + g.count, 0)
}

export function shortDate(iso) {
  return localDay(iso)
}

// "as of Sep 14, 03:12" — a stage is a dated local fact, never a live read.
export function asOf(iso) {
  if (!iso) return null
  const stamp = localStamp(iso)
  return stamp === '—' ? iso : stamp
}

// The ledger's session rows, keyed by the task whose run produced them. Read
// off the same rows the Sessions card draws, so a task's figure and the
// evidence list can never disagree about which sessions exist.
export function sessionsByTask(rows) {
  const out = new Map()
  for (const r of rows || []) {
    if (r.task_id === null || r.task_id === undefined) continue
    if (!out.has(r.task_id)) out.set(r.task_id, [])
    out.get(r.task_id).push(r)
  }
  return out
}

// A sum over rows whose cost may be missing. The qualifier rides inside the
// number: `≥ $4.10` when some rows have no usage, `no usage` when none do —
// never `$0.00`, which would be a claim, not an absence. A shared session's
// cost is counted under its primary feature, so it adds nothing here.
export function costSum(rows) {
  const own = (rows || []).filter(r => r.is_primary !== false)
  const { t } = formatter()
  if (!own.length) return t(rows?.length ? 'misc.ledger_format.charged_elsewhere' : 'misc.ledger_format.no_usage')
  const known = own.filter(r => r.cost_usd !== null && r.cost_usd !== undefined)
  if (!known.length) return t('misc.ledger_format.no_usage')
  const total = money(known.reduce((n, r) => n + r.cost_usd, 0))
  return known.length < own.length ? `≥ ${total}` : total
}

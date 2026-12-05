// The Workbench tab's model: a slot as editable rows, and rows back into the
// `SlotLayout` a save writes. Rows cover the contributions the registry knows;
// ids it does not know (an extension disabled or removed) are carried through
// a save at the positions they held, so re-enabling one puts it back (I5).
import { CORE } from './core.js'

// Every slot a core contribution fills, in registry order ('page' has none yet).
export const EDITABLE_SLOTS = [...new Set(CORE.map(c => c.slot)), 'page']
export const LAYOUT_SCHEMA = 'workbench-layout/v1'

const known = (slot, admin, extensions) => [...CORE, ...extensions
  .filter(e => e.renders && e.state === 'trusted')
  .flatMap(e => (e.contributes?.surfaces || []).map(s => ({
    id: `${e.id}.${s.key}`, slot: s.slot, defaultOrder: s.default_order ?? 100,
  })))]
  .filter(c => c.slot === slot && (admin || !c.adminOnly))
  .sort((a, b) => a.defaultOrder - b.defaultOrder || a.id.localeCompare(b.id))

/**
 * One row per known contribution of `slot`, in the order it renders, hidden
 * ones where the project's own layout pins them (else last).
 * `own` is this scope's stored SlotLayout (or undefined: it inherits);
 * `effective` is the resolved slot the server returned for the viewer.
 */
export function slotRows(slot, own, effective, { admin = true, extensions = [] } = {}) {
  const entries = known(slot, admin, extensions)
  const ids = new Set(entries.map(c => c.id))
  const visible = (effective?.order || []).filter(id => ids.has(id))
  const ordered = [...new Set([
    ...(own?.order || []).filter(id => ids.has(id)), ...visible, ...entries.map(c => c.id)])]
  const shown = new Set(visible)
  const hidden = own ? new Set(own.hidden || []) : new Set(ordered.filter(id => !shown.has(id)))
  const open = new Set(own?.open || effective?.open
    || entries.filter(c => c.defaultOpen).map(c => c.id))
  return ordered.map(id => ({ id, hidden: hidden.has(id), open: open.has(id) }))
}

/** Move the row at `from` to `to`; out-of-range is a no-op copy. */
export function moveRow(rows, from, to) {
  if (from === to || to < 0 || to >= rows.length) return rows
  const next = [...rows]
  const [row] = next.splice(from, 1)
  next.splice(to, 0, row)
  return next
}

// `stored` with its known ids replaced, in sequence, by `order`: an unknown id
// keeps its index among them.
function mergeOrder(stored, order, ids) {
  const queue = [...order]
  const out = stored.map(id => (ids.has(id) ? queue.shift() : id)).filter(Boolean)
  return [...out, ...queue]
}

const unknownOf = (list, ids) => (list || []).filter(id => !ids.has(id))

/** The SlotLayout a save writes for `rows`, keeping `stored`'s unknown ids. */
export function toSlotLayout(slot, rows, stored) {
  const ids = new Set([...CORE.filter(c => c.slot === slot).map(c => c.id), ...rows.map(r => r.id)])
  const out = {
    order: mergeOrder(stored?.order || [], rows.map(r => r.id), ids),
    hidden: [...rows.filter(r => r.hidden).map(r => r.id), ...unknownOf(stored?.hidden, ids)],
  }
  if (slot === 'feature.section') {
    out.open = [...rows.filter(r => r.open).map(r => r.id), ...unknownOf(stored?.open, ids)]
  }
  return out
}

/**
 * The layout a save sends: `stored`'s slots, with each slot in `edits`
 * (slot → rows) rewritten; `theme` '' means inherit and is dropped.
 */
export function buildLayout(stored, edits, theme) {
  const slots = { ...(stored?.slots || {}) }
  for (const [slot, rows] of Object.entries(edits)) {
    slots[slot] = toSlotLayout(slot, rows, stored?.slots?.[slot])
  }
  const doc = { schema: LAYOUT_SCHEMA, slots }
  if (theme) doc.theme = theme
  return doc
}

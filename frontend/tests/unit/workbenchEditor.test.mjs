// Feature #207 S2 — the Workbench tab's row model and the layout it saves.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { buildLayout, moveRow, slotRows, toSlotLayout } from '../../src/workbench/editor.js'
import { defaultSlot } from '../../src/workbench/core.js'

const ids = rows => rows.map(r => r.id)

test('no stored layout: rows are the core defaults, none hidden', () => {
  const rows = slotRows('feature.section', undefined, defaultSlot('feature.section'))
  assert.deepEqual(ids(rows), defaultSlot('feature.section').order)
  assert.equal(rows.filter(r => r.hidden).length, 0)
  assert.deepEqual(rows.filter(r => r.open).map(r => r.id), ['core.tasks', 'core.defects'])
})

test('own layout pins a hidden row in place', () => {
  const own = { order: ['core.defects', 'core.branch'], hidden: ['core.branch'] }
  const effective = { order: ['core.defects', 'core.spec', 'core.slices', 'core.images', 'core.tasks',
    'core.sessions', 'core.related'], open: ['core.defects'] }
  const rows = slotRows('feature.section', own, effective)
  assert.deepEqual(ids(rows).slice(0, 2), ['core.defects', 'core.branch'])
  assert.equal(rows[1].hidden, true)
  assert.equal(rows.length, 8)
})

test('inherited layout: ids the global row hides read as hidden', () => {
  const effective = { order: defaultSlot('nav').order.filter(id => id !== 'core.audit') }
  const rows = slotRows('nav', undefined, effective)
  assert.equal(rows.find(r => r.id === 'core.audit').hidden, true)
})

test('non-admin rows omit admin-only contributions', () => {
  const rows = slotRows('nav', undefined, defaultSlot('nav', { admin: false }), { admin: false })
  assert.ok(!ids(rows).includes('core.trace'))
})

test('moveRow moves and ignores out-of-range', () => {
  const rows = [{ id: 'a' }, { id: 'b' }, { id: 'c' }]
  assert.deepEqual(ids(moveRow(rows, 2, 0)), ['c', 'a', 'b'])
  assert.equal(moveRow(rows, 0, -1), rows)
})

test('a save keeps unknown ids at their positions', () => {
  const stored = { order: ['notes.panel', 'core.loop'], hidden: ['gone.x'] }
  const rows = slotRows('overview.panel', stored, defaultSlot('overview.panel'))
  const swapped = moveRow(rows, 1, 0)
  const out = toSlotLayout('overview.panel', swapped, stored)
  assert.equal(out.order[0], 'notes.panel')
  assert.equal(out.order[1], swapped[0].id)
  assert.ok(out.hidden.includes('gone.x'))
  assert.equal(out.open, undefined)
})

test('buildLayout rewrites only edited slots and drops an inherited theme', () => {
  const stored = { schema: 'workbench-layout/v1', slots: { nav: { hidden: ['core.audit'] } }, theme: 'pixel' }
  const rows = slotRows('pipeline.tab', undefined, defaultSlot('pipeline.tab'))
  rows[2] = { ...rows[2], hidden: true }
  const doc = buildLayout(stored, { 'pipeline.tab': rows }, '')
  assert.deepEqual(doc.slots.nav, { hidden: ['core.audit'] })
  assert.deepEqual(doc.slots['pipeline.tab'].hidden, ['core.tasks'])
  assert.equal('theme' in doc, false)
  assert.equal(buildLayout(null, {}, 'classic').theme, 'classic')
})

test('enabled extension surfaces can be reordered and hidden without duplicate ids', () => {
  const extensions = [{ id: 'calendar', state: 'trusted', renders: true, contributes: {
    surfaces: [{ key: 'month', slot: 'overview.panel', default_order: 5 }],
  } }]
  const stored = { order: ['calendar.month', 'core.loop', 'retired.panel'], hidden: [] }
  const effective = { order: ['calendar.month', ...defaultSlot('overview.panel').order] }
  const rows = slotRows('overview.panel', stored, effective, { extensions })
  assert.equal(rows[0].id, 'calendar.month')
  const moved = moveRow(rows, 0, 2).map(row => ({ ...row, hidden: row.id === 'calendar.month' }))
  const out = toSlotLayout('overview.panel', moved, stored)
  assert.equal(out.order.filter(id => id === 'calendar.month').length, 1)
  assert.equal(out.order.filter(id => id === 'retired.panel').length, 1)
  assert.equal(out.order.indexOf('calendar.month'), 3)
  assert.deepEqual(out.hidden, ['calendar.month'])
})

test('disabled or untrusted extension surfaces stay retained but are not editable', () => {
  const extensions = [
    { id: 'off', state: 'trusted', renders: false, contributes: { surfaces: [{ key: 'panel', slot: 'overview.panel' }] } },
    { id: 'untrusted', state: 'discovered', renders: false, contributes: { surfaces: [{ key: 'panel', slot: 'overview.panel' }] } },
  ]
  const stored = { order: ['off.panel', 'untrusted.panel', 'core.loop'], hidden: ['off.panel'] }
  const rows = slotRows('overview.panel', stored, defaultSlot('overview.panel'), { extensions })
  assert.ok(ids(rows).every(id => id.startsWith('core.')))
  const out = toSlotLayout('overview.panel', rows, stored)
  assert.deepEqual(out.order.slice(0, 2), ['off.panel', 'untrusted.panel'])
  assert.deepEqual(out.hidden, ['off.panel'])
})

test('extension page surfaces are editable with their declared ids', () => {
  const extensions = [{ id: 'custom', state: 'trusted', renders: true, contributes: {
    surfaces: [{ key: 'dashboard', slot: 'page' }],
  } }]
  const rows = slotRows('page', undefined, { order: ['custom.dashboard'] }, { extensions })
  assert.deepEqual(ids(rows), ['custom.dashboard'])
  assert.equal(rows[0].hidden, false)
})

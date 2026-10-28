import { test } from 'node:test'
import assert from 'node:assert/strict'
import { rowVerbs } from '../../src/utils/defectVerbs.js'

const d = over => ({ status: 'open', feature_id: 242, fix_task_id: null,
                     triage_state: null, queue_position: null, ...over })

test('an open, attributed defect without a fix task', () => {
  assert.deepEqual(rowVerbs(d()), ['fix_link', 'merge', 'decline', 'attribute', 'attach'])
})

test('an open defect with a fix task unlinks or moves it', () => {
  assert.deepEqual(rowVerbs(d({ fix_task_id: 124 })),
    ['fix_clear', 'fix_move', 'merge', 'decline', 'attribute', 'attach'])
})

test('snooze only where the server takes it: open and unattributed', () => {
  assert.ok(rowVerbs(d({ feature_id: null })).includes('snooze'))
  assert.ok(!rowVerbs(d()).includes('snooze'))
})

test('a snoozed defect is unsnoozed', () => {
  assert.deepEqual(rowVerbs(d({ feature_id: null, triage_state: 'snoozed', queue_position: 'snoozed' })),
    ['unsnooze', 'attribute', 'attach'])
})

test('closed reopens; declined restores', () => {
  assert.deepEqual(rowVerbs(d({ status: 'closed' })), ['reopen', 'attribute', 'attach'])
  assert.deepEqual(rowVerbs(d({ status: 'closed', triage_state: 'declined', queue_position: 'declined' })),
    ['restore', 'attribute', 'attach'])
})

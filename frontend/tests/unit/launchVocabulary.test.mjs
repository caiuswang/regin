import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  declares, effortChoices, settleVocabulary, showsEffort,
} from '../../src/utils/launchVocabulary.js'

const KIMI = {
  fields: { sdk: ['model', 'permission_mode', 'effort'], tmux: ['model'] },
  models: [
    { id: 'k3', label: 'K3', efforts: ['low', 'high', 'max'], default_effort: 'high' },
    { id: 'hs', label: 'HS', efforts: [], default_effort: '' },
  ],
  default_model: 'hs',
  permission_modes: ['yolo', 'plan'],
}

test('fields are read per launch mode', () => {
  assert.equal(declares(KIMI, 'effort', 'sdk'), true)
  assert.equal(declares(KIMI, 'effort', 'tmux'), false)
  assert.equal(declares(null, 'effort'), true)
})

test('a listed model is held to its own efforts, a custom one to the union', () => {
  assert.deepEqual(effortChoices(KIMI, 'k3'), ['low', 'high', 'max'])
  assert.deepEqual(effortChoices(KIMI, 'hs'), [])
  assert.deepEqual(effortChoices(KIMI, 'custom-x'), ['low', 'high', 'max'])
  // Unset is the provider's default model.
  assert.deepEqual(effortChoices(KIMI, ''), [])
})

test('the effort control hides for a model without the knob', () => {
  assert.equal(showsEffort(KIMI, 'hs'), false)
  assert.equal(showsEffort(KIMI, 'k3'), true)
  assert.equal(showsEffort(KIMI, 'k3', 'tmux'), false)
})

test('settle clears values the new choice does not declare', () => {
  assert.deepEqual(
    settleVocabulary(KIMI, { model: 'hs', effort: 'xhigh', permission_mode: 'acceptEdits' }),
    { effort: '', permission_mode: '' })
  assert.deepEqual(
    settleVocabulary(KIMI, { model: 'k3', effort: 'max', permission_mode: 'plan' }),
    { effort: 'max', permission_mode: 'plan' })
  assert.deepEqual(
    settleVocabulary(KIMI, { model: 'k3', effort: 'max', permission_mode: 'plan', mode: 'tmux' }),
    { effort: '', permission_mode: '' })
})

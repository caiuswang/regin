import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readableCodexText } from '../../src/utils/collaborationMessage.js'
import { spanBody } from '../../src/utils/spanBody.js'
import { bindFormatter } from '../../src/i18n/active.js'

bindFormatter({ t: key => key })

test('collaboration reader keeps literal body and all recipients', () => {
  const body = spanBody({ name: 'tool.collaboration.send_message', attributes: {
    collaboration_operation: 'send_message', collaboration_sender: 'sender',
    collaboration_recipients: ['a', 'b'], collaboration_message: 'Review **this**.',
  } })
  assert.equal(body.text, 'sender → a, b\n\nReview **this**.')
  assert.equal(body.verbatim, true)
})

test('message without a route stays readable and unrelated tools stay empty', () => {
  assert.equal(spanBody({ name: 'tool.send_message', attributes: {
    collaboration_operation: 'send_message', collaboration_message: 'hello',
  } }).text, 'hello')
  assert.equal(spanBody({ name: 'tool.other', attributes: { message: 'hello' } }).text, '')
})


test('encrypted live-hook message explains unavailable text without exposing ciphertext', () => {
  const encrypted = 'gAAAA' + 'A'.repeat(120) + '=='
  const body = spanBody({ name: 'tool.collaborationsend_message', attributes: {
    collaboration_operation: 'send_message', collaboration_recipients: ['reviewer'],
    collaboration_message: encrypted,
  } })
  assert.equal(body.text, 'reviewer\n\nsessions.span_body.encrypted_collaboration')
  assert.equal(body.text.includes(encrypted), false)
})


test('task and subagent prompt readers suppress encrypted text inside wrappers', () => {
  const encrypted = 'gAAAA' + 'A'.repeat(120) + '=='
  for (const name of ['prompt', 'subagent.start', 'tool.Agent']) {
    const key = name === 'prompt' ? 'text' : 'prompt'
    const body = spanBody({ name, attributes: { [key]: `Task: ${encrypted}\nEnd` } })
    assert.equal(body.text, 'Task: sessions.span_body.encrypted_collaboration\nEnd')
    assert.equal(body.text.includes(encrypted), false)
  }
})


test('shortened encrypted agent descriptions do not leak ciphertext headings', () => {
  assert.equal(readableCodexText(('gAAAA' + 'A'.repeat(120)).slice(0, 80)),
    'sessions.span_body.encrypted_collaboration')
})

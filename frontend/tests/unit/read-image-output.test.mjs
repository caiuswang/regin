import { test } from 'node:test'
import assert from 'node:assert/strict'
import { isImageRead, readImageSource, readSpanSource } from '../../src/components/files/source.js'
import { TIER_CONDENSED, TIER_FULL, tierOf } from '../../src/components/conversation/dispatch.js'
import { presentFor, spanHasBody } from '../../src/utils/presentModel.js'
import { visibleAttributeKeys } from '../../src/utils/spanAttributes.js'
import { spanBody } from '../../src/utils/spanBody.js'
import { bindFormatter } from '../../src/i18n/active.js'

bindFormatter({ t: key => key })

const image = { type: 'image', source: { type: 'base64', media_type: 'image/png', data: 'iVBORw0KGgo=' } }
const read = attributes => ({ name: 'tool.Read', trace_id: 'S', span_id: 'r1', attributes })

test('an image result never reaches the reader as base64', () => {
  const body = spanBody(read({ tool_output: [{ type: 'text', text: 'caption' }, image] }))
  assert.equal(body.key, 'tool_output')
  assert.equal(body.text, 'caption')
  assert.doesNotMatch(body.text, /iVBOR/)
})

test('a Read with an image result opens through its span', () => {
  assert.deepEqual(readSpanSource(read({ tool_output: [image] })), { session: 'S', span: 'r1' })
})

test('a hook row marked as an image Read opens through its span', () => {
  const attrs = { file_path: '/tmp/a.png', image_dimensions: { originalWidth: 1 } }
  assert.deepEqual(readSpanSource(read(attrs)), { session: 'S', span: 'r1' })
})

test('a text Read with nothing captured still offers nothing', () => {
  assert.equal(readSpanSource(read({ file_path: '/tmp/a.py' })), null)
  assert.equal(readSpanSource(read({ tool_output: [{ type: 'text', text: 'x' }] })), null)
  assert.deepEqual(readSpanSource(read({ content: 'x' })), { session: 'S', span: 'r1' })
})

test('an image Read is told apart from what the structural map leaves of it', () => {
  assert.equal(isImageRead(read({ image_dimensions: { originalWidth: 1 } })), true)
  assert.equal(isImageRead(read({ tool_output: [image] })), true)
  assert.equal(isImageRead(read({ content: 'x' })), false)
  assert.equal(isImageRead({ name: 'tool.Bash', attributes: { tool_output: [image] } }), false)
  assert.equal(readImageSource(read({ content: 'x' })), null)
  assert.deepEqual(readImageSource(read({ tool_output: [image] })), { session: 'S', span: 'r1' })
})

test('an image Read tiers as a full card, a text Read as a condensed row', () => {
  assert.equal(tierOf(read({ image_dimensions: { originalWidth: 1 } })), TIER_FULL)
  assert.equal(tierOf(read({ content: 'x' })), TIER_CONDENSED)
})

test('an image-only result has no placeholder text and still counts as a body', () => {
  const span = read({ tool_output: [image], image_dimensions: { originalWidth: 1 } })
  assert.equal(spanBody(span).text, '')
  assert.equal(spanHasBody(span), true)
  const vm = presentFor(span)
  assert.equal(vm.isImageRead, true)
  assert.equal(vm.empty, false)
})

test('the raw image JSON reaches neither the rail nor the reader table', () => {
  const span = read({ file_path: '/tmp/a.png', tool_output: [image] })
  assert.deepEqual(visibleAttributeKeys(span), ['file_path'])
  assert.ok(presentFor(span).attrs.every(attr => attr.k !== 'tool_output'))
})

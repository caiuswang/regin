import assert from 'node:assert/strict'
import test from 'node:test'
import { diffRows, inlineParts } from '../../src/utils/codexDiff.js'

test('按区块和上下文隔开增删，保留空行、缩进及末尾换行标记', () => {
  const note = '\\ No newline at end of file'
  const diff = ['@@ -1,3 +1,3 @@', '-old', note, '+new', note, '-', '   text', '+', '@@ -5 +5 @@', '-a', '@@ -7 +6 @@', '+b', '']
  assert.deepEqual(diffRows(diff.join('\n')), [
    { meta: diff[0] },
    { before: { text: 'old', note }, after: { text: 'new', note } },
    { before: { text: '' }, after: undefined },
    { context: '  text' },
    { before: undefined, after: { text: '' } },
    { meta: diff[8] },
    { before: { text: 'a' }, after: undefined },
    { meta: diff[10] },
    { before: undefined, after: { text: 'b' } },
  ])
  assert.deepEqual(diffRows(''), [])
})

test('行内分段可以还原两侧全文，超出词级比较预算也不截断', () => {
  for (const [before, after] of [['  名称 = 1', '\t名称 = 2'], ['a '.repeat(500), 'b '.repeat(500)]]) {
    const parts = inlineParts({ before: { text: before }, after: { text: after } })
    assert.equal(parts.filter(p => !p.added).map(p => p.value).join(''), before)
    assert.equal(parts.filter(p => !p.removed).map(p => p.value).join(''), after)
  }
})

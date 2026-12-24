import { test } from 'node:test'
import assert from 'node:assert/strict'
import { bindFormatter } from '../../src/i18n/active.js'
import { presentFor } from '../../src/utils/presentModel.js'

test('聚合差异只复制一次且不提示缺失', () => {
  bindFormatter({ t: key => key })
  const vm = presentFor({ name: 'tool.apply_patch', attributes: { status: 'completed', diff: '+aggregate' } })
  assert.equal(vm.copyText, 'sessions.codex_command.completed\n\n+aggregate')
})

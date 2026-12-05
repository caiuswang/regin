import { test } from 'node:test'
import assert from 'node:assert/strict'
import { spanBody } from '../../src/utils/spanBody.js'
import { bindFormatter } from '../../src/i18n/active.js'

bindFormatter({ t: key => key })

test('工具输出全文保留长 Unicode 字符串及原始结构', () => {
  const long = '完整输出\n'.repeat(20000) + '结尾标记'
  for (const output of ['', long, [{ type: 'text', text: '原始结果' }], { stdout: '部分结果', stderr: '失败' }]) {
    const body = spanBody({ name: 'tool.mcp__example__read', attributes: { tool_output: output } })
    assert.equal(body.key, 'tool_output')
    assert.equal(body.verbatim, true)
    if (typeof output === 'string') assert.equal(body.text, output)
    else assert.deepEqual(JSON.parse(body.text), output)
  }
})

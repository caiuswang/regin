import { test } from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import vm from 'node:vm'

const source = readFileSync(new URL('../../src/components/TraceVitalsStrip.vue', import.meta.url), 'utf8')
const computation = source.match(/const toolCalls = computed\(\(\) => \{([\s\S]*?)\n\}\)/)[1]
const count = rollupData => vm.runInNewContext(`(() => {${computation}})()`, { props: { rollupData } })

test('session_tool_count_excludes_assistant_spend_buckets', () => {
  assert.equal(count({ rollup: [
    { name: 'Bash', calls: 1 },
    { name: 'apply_patch', calls: 1 },
    { name: 'assistant_text', calls: 2 },
    { name: 'assistant_thinking', calls: 3 },
  ] }), 2)
  assert.equal(count({ rollup: [{ name: 'assistant_text', calls: 2 }] }), 0)
  assert.equal(count(null), null)
})

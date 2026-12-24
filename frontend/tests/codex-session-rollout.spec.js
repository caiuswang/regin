import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { test, expect } from './auth-fixture.js'
import { selectViewMode } from './helpers/viewMode.js'

const ROOT = resolve(import.meta.dirname, '../..')
const SID = '01a19c17-3444-7d70-afb6-220e8e4af5ba'

test('Codex rollout shows two tool calls alongside its two assistant replies', async ({ page }) => {
  execFileSync(resolve(ROOT, '.venv/bin/python'), ['-c', `
from lib.trace.transcript_import import import_session
from lib.providers.codex import CodexProvider
sid, errors = import_session(CodexProvider(), 'tests/fixtures/codex/item_model.jsonl')
assert sid == '${SID}' and not errors, (sid, errors)
`], {
    cwd: ROOT,
    env: { ...process.env, REGIN_TURN_TRACE_STATE_DIR: resolve(process.env.REGIN_DATA_DIR, 'codex-rollout-seen') },
    encoding: 'utf8',
  })
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`/trace/sessions/${SID}`)
  await expect(page.getByText('DONE', { exact: true })).toBeVisible()
  await expect(page.getByText(/Run the shell command/).first()).toBeVisible()
  await expect(page.getByText('2 tool calls', { exact: true })).toBeVisible()
  await expect(page.getByText('4 tool calls', { exact: true })).toHaveCount(0)
  await selectViewMode(page, 'Timeline')
  await expect(page.getByTestId('spine-row').first()).toBeVisible()
  expect(errors).toEqual([])
  await page.goto('/trace/sessions')
  await expect(page.locator(`a[href="/trace/sessions/${SID}"]`).first()).toBeVisible()
})

for (const encrypted of [false, true]) {
  test(`Codex collaboration message shows recipients and ${encrypted ? 'encrypted notice' : 'literal message body'}`, async ({ page }) => {
    const sid = encrypted ? '01a19c17-3444-7d70-afb6-220e8e4af5bd' : '01a19c17-3444-7d70-afb6-220e8e4af5bc'
    const message = encrypted ? 'gAAAA' + 'A'.repeat(120) + '==' : 'Review **literal** instructions.'
    execFileSync(resolve(ROOT, '.venv/bin/python'), ['-c', `
import json, tempfile
from pathlib import Path
from lib.trace.transcript_import import import_session
from lib.providers.codex import CodexProvider
text = Path('tests/fixtures/codex/item_model.jsonl').read_text().replace('${SID}', '${sid}')
record = {'timestamp': '2026-11-02T10:01:00Z', 'type': 'event_msg', 'payload': {
    'type': 'item_completed', 'item': {'type': 'CollabAgentToolCall', 'id': 'message-card',
    'tool': 'send_message', 'status': 'completed', 'sender_thread_id': '${sid}',
    'receiver_thread_ids': ['reviewer-a', 'reviewer-b'], 'prompt': '${message}'}}}
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'rollout.jsonl'
    path.write_text(text + '\\n' + json.dumps(record) + '\\n')
    result, errors = import_session(CodexProvider(), str(path))
    assert result == '${sid}' and not errors, (result, errors)
`], {
      cwd: ROOT,
      env: { ...process.env, REGIN_TURN_TRACE_STATE_DIR: resolve(process.env.REGIN_DATA_DIR, 'codex-collaboration-seen') },
      encoding: 'utf8',
    })
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    await page.goto(`/trace/sessions/${sid}`)
    const card = page.getByTestId('collaboration-card')
    await expect(card).toBeVisible()
    await expect(card).toContainText('reviewer-a, reviewer-b')
    await expect(card).toContainText(encrypted ? 'Message unavailable: Codex recorded encrypted text; regin has no decryption key.' : message)
    if (encrypted) await expect(card).not.toContainText(message)
    await expect(card).toContainText('completed')
    expect(errors).toEqual([])
  })

}

test('test_codex_shows_a_background_cell_and_a_collaboration_message_in_the_session', async ({ page }) => {
  const sid = '01a19c17-3444-7d70-afb6-220e8e4af5be'
  execFileSync(resolve(ROOT, '.venv/bin/python'), ['-c', `
import json, tempfile
from pathlib import Path
from lib.trace.transcript_import import import_session
from lib.providers.codex import CodexProvider

text = Path('tests/fixtures/codex/item_model.jsonl').read_text().replace('${SID}', '${sid}')
records = [
    {'type': 'response_item', 'payload': {'type': 'custom_tool_call',
        'name': 'exec', 'call_id': 'cell-launch'}},
    {'type': 'response_item', 'payload': {'type': 'custom_tool_call_output',
        'call_id': 'cell-launch', 'output': 'Script running with cell ID 42\\n'}},
    {'type': 'response_item', 'payload': {'type': 'agent_message', 'id': 'incoming',
        'author': '/root/reviewer', 'recipient': '/root',
        'content': [{'type': 'input_text', 'text': 'Review **literal** text.'}]}},
]
with tempfile.TemporaryDirectory() as directory:
    path = Path(directory) / 'rollout.jsonl'
    rows = [json.dumps({'timestamp': '2026-11-02T11:49:00Z', **r}) for r in records]
    path.write_text(text + '\\n' + '\\n'.join(rows) + '\\n')
    result, errors = import_session(CodexProvider(), str(path))
    assert result == '${sid}' and not errors, (result, errors)
`], {
    cwd: ROOT,
    env: { ...process.env, REGIN_TURN_TRACE_STATE_DIR: resolve(process.env.REGIN_DATA_DIR, 'codex-cell-seen') },
    encoding: 'utf8',
  })
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`/trace/sessions/${sid}`)
  const cell = page.getByText('Background cell 42', { exact: true })
  await expect(cell).toBeVisible()
  const card = page.getByTestId('collaboration-card')
  await expect(card).toContainText('/root/reviewer')
  await expect(card.locator('strong')).toHaveText('literal')
  await expect(card).toContainText('Review literal text.')
  await page.getByRole('button', { name: 'Show span details' }).click()
  await card.getByTitle('agent_message', { exact: true }).click()
  await expect(page.getByTestId('collaboration-detail')).toContainText('/root/reviewer → /root')
  expect(errors).toEqual([])
})

import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, writeFileSync } from 'node:fs'
import { randomUUID } from 'node:crypto'
import { tmpdir } from 'node:os'
import { join, resolve } from 'node:path'
import { expect, test } from './auth-fixture.js'

const ROOT = resolve(import.meta.dirname, '../..')
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
  'base64',
)

test('test_codex_artifact_preview', async ({ page }) => {
  const sid = randomUUID()
  const cwd = mkdtempSync(join(tmpdir(), 'regin-codex-artifacts-'))
  mkdirSync(join(cwd, 'docs'))
  writeFileSync(join(cwd, 'docs', 'notebook-conversation-products.md'), '# Research\n\nLine two\n')
  writeFileSync(join(cwd, 'docs', 'shot.png'), PNG)

  const source = join(ROOT, 'tests/fixtures/codex/item_model.jsonl')
  const rollout = join(cwd, 'rollout.jsonl')
  const script = `
import json
from pathlib import Path
from lib.trace.transcript_import import import_session
from lib.providers.codex import CodexProvider

sid = ${JSON.stringify(sid)}
cwd = ${JSON.stringify(cwd)}
text = Path(${JSON.stringify(source)}).read_text().replace('01a19c17-3444-7d70-afb6-220e8e4af5ba', sid).replace('file:///work/demo', 'file://' + cwd)
record = {'timestamp': '2026-11-02T10:02:00Z', 'type': 'event_msg', 'payload': {
    'type': 'item_completed', 'thread_id': sid,
    'item': {'type': 'AgentMessage', 'id': 'artifact-message', 'phase': 'final_answer',
             'content': [{'type': 'Text', 'text': '调研文档：[notebook-conversation-products.md](docs/notebook-conversation-products.md#L2)\\n\\n![截图](docs/shot.png)'}]}}}
Path(${JSON.stringify(rollout)}).write_text(text + '\\n' + json.dumps(record, ensure_ascii=False) + '\\n')
result, errors = import_session(CodexProvider(), str(Path(${JSON.stringify(rollout)})))
assert result == sid and not errors, (result, errors)
from lib import hook_plugin
hook_plugin.set_active_agent_type('codex')
try:
    hook_plugin.post_span(
        trace_id=sid, name='session.start', span_id='artifact-session-start',
        start_time='2026-11-02T10:02:01.000000', end_time='2026-11-02T10:02:01.100000',
        attributes={'cwd': cwd, 'agent_type': 'codex'},
    )
finally:
    hook_plugin.set_active_agent_type(None)
`
  execFileSync(resolve(ROOT, '.venv/bin/python'), ['-c', script], {
    cwd: ROOT,
    env: { ...process.env, REGIN_TURN_TRACE_STATE_DIR: join(cwd, 'seen') },
    encoding: 'utf8',
  })

  await page.goto(`/trace/sessions/${sid}`)
  const card = page.locator('[data-component="src/components/conversation/cards/AssistantResponseCard.vue"]')
    .filter({ hasText: '调研文档' }).last()
  await expect(card).toBeVisible()
  const image = card.locator('img[alt="截图"]')
  await expect(image).toHaveAttribute('src', /^blob:/)
  await expect.poll(() => image.evaluate((el) => el.complete && el.naturalWidth)).toBeGreaterThan(0)
  expect(await card.evaluate((el) => el.scrollWidth <= el.clientWidth)).toBe(true)

  await card.getByRole('link', { name: 'notebook-conversation-products.md' }).click()
  const drawer = page.getByTestId('file-preview-drawer')
  await expect(drawer).toBeVisible()
  await expect(drawer.getByTestId('file-viewer-name')).toHaveText('notebook-conversation-products.md')
  await expect(drawer.getByTestId('file-markdown-view')).toContainText('Line two')
  await drawer.getByTestId('file-preview-close').click()
  await expect(drawer).toHaveCount(0)
})

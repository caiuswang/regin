import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

async function openPatchCalls(page, calls) {
  const traceId = randomUUID()
  const promptId = randomUUID()
  await page.goto('/trace/sessions')
  await page.evaluate(() => localStorage.setItem('regin_locale', 'zh-CN'))
  const response = await page.request.post('/api/session-spans', {
    data: [
      { trace_id: traceId, span_id: promptId, name: 'prompt',
        start_time: '2026-06-01T09:00:00Z', attributes: { text: '检查文件变更', is_test: true } },
      ...calls.map(({ spanName = 'tool.apply_patch', ...attrs }, index) => ({
        trace_id: traceId, parent_id: promptId, span_id: randomUUID(), name: spanName,
        status_code: attrs.status === 'failed' ? 'ERROR' : 'OK',
        start_time: `2026-06-01T09:00:0${index + 1}Z`,
        attributes: { tool_name: 'apply_patch', tool_use_id: randomUUID(), is_test: true, ...attrs },
      })),
    ],
  })
  expect(response.ok(), await response.text()).toBeTruthy()
  await page.goto(`/trace/sessions/${traceId}?view=conversation`)
  const cards = page.getByTestId('codex-patch-card')
  await expect(cards).toHaveCount(calls.length)
  return cards
}

test('test_codex_patch_card_by_file', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const literal = '<strong>**字面内容**</strong>'
  const card = await openPatchCalls(page, [{ status: 'completed', file_changes: [
    { op: 'add', path: 'src/新文件.js', diff: `+${literal}` },
    { op: 'move', path: 'src/old.py', to: 'src/new.py', diff: '@@\n-before\n+after' },
  ] }])
  await card.locator('summary').click()
  const files = card.locator('section')
  await expect(files).toHaveCount(2)
  for (const text of ['新增', 'src/新文件.js', `+${literal}`]) {
    await expect(files.nth(0)).toContainText(text)
  }
  await expect(files.nth(0).locator('strong', { hasText: '字面内容' })).toHaveCount(0)
  for (const text of ['移动', 'src/old.py', 'src/new.py', '-before', '+after']) {
    await expect(files.nth(1)).toContainText(text)
  }
  await expect(files.nth(0)).not.toContainText('-before')
  await expect(files.nth(1)).not.toContainText(literal)
  expect(errors).toEqual([])
})

test('test_codex_patch_missing_or_failed', async ({ page }) => {
  const diagnostic = 'apply_patch verification failed: 找不到原有行'
  const cards = await openPatchCalls(page, [
    { status: 'completed', file_path: 'historical.py' },
    { spanName: 'tool.failure', file_path: 'hook.py', error: '补丁被拒绝' },
    { status: 'failed', error: diagnostic, file_changes: [
      { op: 'update', path: 'failed.py', diff: '@@\n-old\n+unapplied' },
    ] },
  ])
  await cards.first().locator('summary').click()
  await expect(cards.first()).toContainText('historical.py')
  await expect(cards.first()).toContainText('差异不可用')
  const hook = cards.nth(1)
  await hook.locator('summary').click()
  for (const text of ['hook.py', '操作失败', '补丁被拒绝', '差异不可用']) {
    await expect(hook).toContainText(text)
  }
  await cards.last().locator('summary').click()
  await expect(cards.last()).toContainText('failed.py')
  await expect(cards.last()).toContainText('操作失败')
  await expect(cards.last()).toContainText(diagnostic)
  await expect(cards.last()).not.toContainText('+unapplied')
})

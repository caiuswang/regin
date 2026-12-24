import { randomUUID } from 'node:crypto'
import { expect, test } from './auth-fixture.js'

async function openLetters(page, letters) {
  const traceId = randomUUID()
  const prompt = { name: 'prompt', span_id: 'prompt-' + traceId, attributes: { text: '查看协作消息', is_test: true } }
  const spans = [prompt, ...Object.entries(letters).map(([sender, body]) => ({
    name: 'tool.agent_message', span_id: randomUUID(), parent_id: prompt.span_id,
    attributes: {
      tool_name: 'agent_message', collaboration_operation: 'agent_message',
      collaboration_sender: sender, collaboration_recipients: ['/root'], status: 'completed', ...body,
    },
  }))]
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const result = await page.request.post('/api/session-spans', {
    headers: { Authorization: 'Bearer ' + token },
    data: spans.map((span, i) => ({ ...span, trace_id: traceId, start_time: '2026-01-01T00:00:0' + i })),
  })
  expect(result.ok()).toBeTruthy()
  await page.goto('/trace/sessions/' + traceId)
  await page.getByRole('button', { name: 'Show span details' }).click()
}

async function surfaces(page, sender) {
  const route = sender + ' → /root'
  const card = page.getByTestId('collaboration-card').filter({ hasText: route })
  await card.getByTitle('agent_message', { exact: true }).click()
  const detail = page.getByTestId('collaboration-detail')
  await expect(detail).toContainText(route)
  return [card, detail]
}

test('test_codex_mail_markdown_in_trace', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  const markdown = ['- 清单', '', '| 列 |', '| --- |', '| 值 |', '', '```', '**原文**', '```',
    '', '[资料](https://example.org/docs)'].join('\n')
  await openLetters(page, { '/root/worker': { collaboration_parts: [{ kind: 'text', text: markdown }] } })
  for (const surface of await surfaces(page, '/root/worker')) {
    await expect(surface.getByRole('listitem')).toHaveText('清单')
    await expect(surface.getByRole('cell', { name: '值' })).toBeVisible()
    await expect(surface.locator('pre code')).toHaveText('**原文**')
    await expect(surface.getByRole('link', { name: '资料' })).toHaveAttribute('href', 'https://example.org/docs')
    await expect(surface).toContainText('completed')
  }
  expect(errors).toEqual([])
})

test('test_codex_mail_part_fallback', async ({ page }) => {
  const cipher = 'gAAAA' + 'X'.repeat(90)
  await openLetters(page, {
    mixed: { collaboration_message: '被覆盖的旧正文', collaboration_parts: [
      { kind: 'text', text: '**起始**' }, { kind: 'unavailable', text: cipher }, { kind: 'text', text: '**结束**' },
    ] },
    legacy: { collaboration_message: '旧式 **正文** ' + cipher, collaboration_message_encrypted: true },
    empty: {},
  })
  for (const surface of await surfaces(page, 'mixed')) {
    await expect(surface).toContainText(/起始\s*This part is encrypted\.\s*结束/)
    await expect(surface.locator('strong')).toHaveText(['起始', '结束'])
    await expect(surface).not.toContainText('被覆盖的旧正文')
  }
  await expect(page.locator('body')).not.toContainText(cipher)
  for (const surface of await surfaces(page, 'legacy')) {
    await expect(surface.locator('strong')).toHaveText('正文')
    await expect(surface.getByText('Message unavailable: Codex recorded encrypted text; regin has no decryption key.', { exact: true })).toBeVisible()
  }
  await expect(page.locator('body')).not.toContainText(cipher)
  for (const surface of await surfaces(page, 'empty')) {
    await expect(surface).toContainText('The source provided no message body.')
  }
})

test('test_codex_mail_envelope_in_presentation', async ({ page }) => {
  const header = 'Message Type: MESSAGE\nTask name: /root\nSender: /root/worker\nPayload:\n'
  const cipher = 'gAAAA' + 'B'.repeat(90)
  await openLetters(page, { '/root/worker': { collaboration_parts: [
    { kind: 'text', text: header + '- 正文' }, { kind: 'unavailable', text: cipher },
  ] } })
  async function check(surface) {
    await expect(surface.getByText('MESSAGE', { exact: true })).toHaveCount(1)
    await expect(surface.getByRole('listitem', { includeHidden: true })).toContainText('正文')
    await expect(surface).toContainText('This part is encrypted.')
    await expect(surface).toContainText('/root/worker → /root')
    await expect(surface).toContainText('completed')
    await expect(surface).not.toContainText('Payload:')
    await expect(surface).not.toContainText(cipher)
  }
  for (const surface of await surfaces(page, '/root/worker')) await check(surface)
  await page.keyboard.press('p')
  const reader = page.getByTestId('span-present-reader')
  await expect(reader).toBeVisible()
  await check(reader)
})

import { chromium, expect } from '@playwright/test'

const [mode, threadId, title, otherId] = process.argv.slice(2)
const baseURL = process.env.REGIN_APPROVAL_TEST_ORIGIN
const token = process.env.REGIN_APPROVAL_TEST_JWT
const browser = await chromium.launch()
const errors = []

async function open(context, path) {
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text())
  })
  await page.goto(path)
  return page
}

function request(surface) {
  return surface.getByTestId('codex-message-request').filter({ hasText: title })
}

async function assertMessage(card, body, tool) {
  for (const text of [title, body, tool, 'external-codex-transport', 'https://example.com/approval']) {
    await expect(card).toContainText(text)
  }
}

async function assertDecisions(card) {
  await expect(card.getByRole('button')).toHaveText(['Allow once', 'Cancel'])
  await expect(card).toContainText('Once for this request only.')
}

try {
  const context = await browser.newContext({ baseURL, locale: 'en-US' })
  await context.addInitScript(({ token }) => {
    localStorage.setItem('regin_auth_token', token)
    localStorage.setItem('regin_auth_user', JSON.stringify({ id: 1, username: 'test-editor', role: 'admin' }))
  }, { token })
  const session = await open(context, `/trace/sessions/${threadId}`)
  const pending = await open(context, '/trace/sessions')
  await pending.locator('.blocker-banner').getByRole('button', {
    name: mode === 'terminal' ? 'View request' : /Answer/,
  }).click()
  const inline = request(session.getByTestId('inline-requests'))
  const popout = request(pending.getByRole('dialog'))
  if (mode === 'terminal') {
    for (const card of [inline, popout]) {
      await assertMessage(card, '审批传输测试正文', 'mcp__regin__send_to_user')
      await expect(card).toContainText('Open the original Codex terminal')
      await expect(card.getByRole('button')).toHaveCount(0)
    }
    const other = await open(context, `/trace/sessions/${otherId}`)
    const owned = other.getByTestId('inline-requests').getByTestId('codex-message-request')
    await assertDecisions(owned)
    process.stdout.write('CHROMIUM_READY\n')
    await expect(inline).toHaveCount(0, { timeout: 15000 })
    await expect(popout).toHaveCount(0, { timeout: 15000 })
    await assertDecisions(owned)
    const ownedPopout = pending.getByRole('dialog').getByTestId('codex-message-request')
    await assertDecisions(ownedPopout)
    process.stdout.write('CHROMIUM_OWNED_READY\n')
    await expect(owned).toHaveCount(0, { timeout: 15000 })
    await expect(ownedPopout).toHaveCount(0, { timeout: 15000 })
  } else {
    for (const card of [inline, popout]) {
      await assertMessage(card, `${title}的正文`, 'send_to_user')
      await assertDecisions(card)
    }
    const allow = mode === 'allow_once'
    const source = allow ? session : pending
    const outcome = source.waitForResponse(response => response.url().endsWith('/external-codex-approval'))
    await (allow ? inline : popout).getByRole('button', { name: allow ? 'Allow once' : 'Cancel', exact: true }).click()
    const response = await outcome
    expect(response.request().postDataJSON().decision).toBe(mode)
    expect(await response.json()).toMatchObject({ delivered: true, request_closed: true })
    await expect(inline).toHaveCount(0)
    await expect(popout).toHaveCount(0)
  }
  expect(errors).toEqual([])
} finally {
  await browser.close()
}

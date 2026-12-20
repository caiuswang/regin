import { chromium, expect } from '@playwright/test'
import { once } from 'node:events'

const [mode, threadId, title, otherId, replacement] = process.argv.slice(2)
const baseURL = process.env.REGIN_APPROVAL_TEST_ORIGIN
const token = process.env.REGIN_APPROVAL_TEST_JWT
const browser = await chromium.launch()
const errors = []
let expectLiveRefusal = false

async function open(context, path) {
  const page = await context.newPage()
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() !== 'error') return
    const expected = expectLiveRefusal && message.text().includes('409')
      && message.location().url.endsWith('/external-codex-takeover')
    if (!expected) errors.push(message.text())
  })
  await page.goto(path)
  return page
}

function request(surface, marker = title) {
  return surface.getByTestId('codex-message-request').filter({ hasText: marker })
}

async function assertMessage(card, body, tool, marker = title) {
  for (const text of [marker, body, tool, 'external-codex-transport', 'https://example.com/approval']) {
    await expect(card).toContainText(text)
  }
}

async function assertDecisions(card) {
  await expect(card.getByRole('button')).toHaveText(['Allow once', 'Cancel'])
  await expect(card).toContainText('Once for this request only.')
}

async function takeover(session, pending) {
  const trigger = session.getByRole('button', { name: 'Take over Codex terminal' })
  await trigger.click()
  const dialog = session.getByRole('dialog', { name: 'Take over Codex terminal' })
  await dialog.getByRole('button', { name: 'Verify original terminal' }).click()
  await expect(dialog).toContainText('Original terminal identified')
  const entry = dialog.getByRole('textbox', { name: 'Resume prompt' })
  await entry.fill('网页验收：确认发送')
  const confirm = dialog.getByRole('button', { name: 'Confirm takeover and resume' })
  expectLiveRefusal = true
  await confirm.click()
  await expect(dialog.getByRole('alert')).toContainText('原 Codex 终端及其运行时仍在运行')
  expectLiveRefusal = false
  process.stdout.write('CHROMIUM_PREPARED\n')
  await once(process.stdin, 'data')
  process.stdin.pause()
  await confirm.click()
  await expect(dialog).toHaveCount(0)
  await decide(session, pending, 'allow_once', '确认发送')

  await trigger.click()
  await expect(dialog).toContainText('regin owns this connection')
  await entry.fill('网页验收：取消发送')
  await dialog.getByRole('button', { name: 'Start new turn' }).click()
  await expect(dialog).toHaveCount(0)
  await decide(session, pending, 'cancel', '取消发送')

  await trigger.click()
  await dialog.getByRole('button', { name: 'Release connection' }).click()
  await expect(dialog.getByRole('button', { name: 'Verify original terminal' })).toBeEnabled()
}

async function decide(session, pending, decision, marker, body = `${marker}的正文`, operation) {
  await pending.locator('.blocker-banner').getByRole('button', { name: /Answer/ }).click()
  const inline = request(session.getByTestId('inline-requests'), marker)
  const popout = request(pending.getByRole('dialog'), marker)
  for (const card of [inline, popout]) {
    if (operation === 'recall') {
      await expect(card).toContainText(marker)
      await expect(card).toContainText('"query": "D438 审批回归"')
      await expect(card).toContainText('"reinforce": false')
      await expect(card).toContainText('Configured memory scope')
    } else {
      await assertMessage(card, body, 'send_to_user', marker)
      if (operation === 'lesson') {
        await expect(card).toContainText('Replace lesson')
        await expect(card).toContainText('Memory ID to replace')
        await expect(card).toContainText(replacement)
      }
    }
    await assertDecisions(card)
  }
  const allow = decision === 'allow_once'
  const source = allow ? session : pending
  const outcome = source.waitForResponse(response => response.url().endsWith('/external-codex-approval'))
  await (allow ? inline : popout).getByRole('button', { name: allow ? 'Allow once' : 'Cancel', exact: true }).click()
  const response = await outcome
  expect(response.request().postDataJSON().decision).toBe(decision)
  expect(await response.json()).toMatchObject({ delivered: true, request_closed: true })
  await expect(inline).toHaveCount(0)
  await expect(popout).toHaveCount(0)
  await pending.keyboard.press('Escape')
}

try {
  const context = await browser.newContext({ baseURL, locale: 'en-US' })
  await context.addInitScript(({ token }) => {
    localStorage.setItem('regin_auth_token', token)
    localStorage.setItem('regin_auth_user', JSON.stringify({ id: 1, username: 'test-editor', role: 'admin' }))
  }, { token })
  const session = await open(context, `/trace/sessions/${threadId}`)
  const pending = await open(context, '/trace/sessions')
  if (mode === 'takeover') {
    await takeover(session, pending)
  } else if (mode === 'daemon') {
    await decide(session, pending, otherId, title, '审批传输测试正文')
  } else if (mode === 'daemon-recall') {
    await decide(session, pending, otherId, title, undefined, 'recall')
  } else if (mode === 'memory-lesson') {
    await decide(session, pending, otherId, title, '审批传输测试正文', 'lesson')
  } else if (mode === 'memory-policy-blocked') {
    const blocked = session.locator('[data-memory-approval-state="policy_blocked"]')
    await expect(blocked).toContainText('Blocked by approval policy')
    await expect(blocked).toContainText('Enable on-request approvals in Codex and retry the call.')
    await expect(blocked).toContainText(title)
    await expect(session.getByTestId('inline-requests')).toHaveCount(0)
    await expect(pending.locator('.blocker-banner')).toHaveCount(0)
  } else if (mode === 'daemon-native') {
    const card = request(session.getByTestId('inline-requests'))
    await assertDecisions(card)
    process.stdout.write('CHROMIUM_READY\n')
    await expect(card).toHaveCount(0, { timeout: 15000 })
  } else {
    await pending.locator('.blocker-banner').getByRole('button', { name: 'View request' }).click()
    const inline = request(session.getByTestId('inline-requests'))
    const popout = request(pending.getByRole('dialog'))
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
  }
  expect(errors).toEqual([])
} finally {
  await browser.close()
}

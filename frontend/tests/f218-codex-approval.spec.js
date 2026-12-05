import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { randomUUID } from 'node:crypto'
import { SCRATCH_DIR } from '../e2e-env.js'
import { test, expect } from './auth-fixture.js'

async function post(page, headers, path, data) {
  const response = await page.request.post(`/api/${path}`, { headers, data })
  const body = await response.json()
  expect(response.ok(), JSON.stringify(body)).toBeTruthy()
  return body
}

async function launch(page, headers, source, cwd) {
  const params = { provider: 'codex', permission_mode: 'default', cwd }
  if (source === 'direct') {
    const settingsPath = '/api/settings/agent-sdk'
    const response = await page.request.get(settingsPath, { headers })
    const { fields } = await response.json()
    const enabled = fields.find(({ key }) => key === 'enabled').value
    const setEnabled = async value => {
      const result = await page.request.put(settingsPath, { headers, data: { enabled: value } })
      expect(result.ok()).toBe(true)
    }
    if (!enabled) await setEnabled(true)
    try {
      const result = await post(page, headers, 'agent-runs', { ...params, prompt: 'Check approvals' })
      expect(result.launched, JSON.stringify(result)).toBe(true)
      return result.trace_id
    } finally {
      if (!enabled) await setEnabled(false)
    }
  }
  const { task } = await post(page, headers, 'tasks', { title: 'Check Codex approvals' })
  await post(page, headers, `tasks/${task.id}/arm`, params)
  const { run } = await post(page, headers, `tasks/${task.id}/run`)
  return run.trace_id
}

const inline = (page, kind) => page.getByTestId('inline-request')
  .filter({ has: page.locator(`[data-scope="${kind}"]`) })
const action = (card, name) => card.getByRole('button', { name, exact: true })
const decideRoute = '**/api/sessions/*/bridge-decide'

async function answer(card, decision) {
  await action(card, decision).click()
  await action(card, 'Confirm').click()
}

async function showScope(dialog, kind) {
  const scope = dialog.locator(`[data-scope="${kind}"]`)
  for (let at = 0; at < 4 && !(await scope.isVisible()); at += 1) {
    await dialog.getByRole('button', { name: 'Next decision' }).click()
  }
  await expect(scope).toBeVisible()
}

async function holdRequest(page, pattern) {
  let arrived
  let release
  const pending = new Promise(resolve => { arrived = resolve })
  const released = new Promise(resolve => { release = resolve })
  await page.route(pattern, async route => {
    arrived()
    await released
    await route.continue()
  }, { times: 1 })
  return { pending, release }
}

test.describe.configure({ mode: 'serial' })

for (const source of ['direct', 'task']) {
  test(`test_f218_codex_approval_in_session [${source}]`, async ({ page, context }) => {
    const subscription = await holdRequest(page, '**/api/notifications/stream/topics')
    const initialFeed = page.waitForResponse('**/api/agent-messages/blockers')
    await page.goto('/trace/sessions')
    await initialFeed
    await subscription.pending
    const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
    const headers = { Authorization: `Bearer ${token}` }
    const cwd = join(SCRATCH_DIR, `f218-${randomUUID()}`)
    mkdirSync(cwd)
    writeFileSync(join(cwd, '.f218-codex-fixture'), '')
    let traceId
    try {
      traceId = await launch(page, headers, source, cwd)
      await expect.poll(async () => {
        const response = await page.request.get('/api/agent-messages/blockers', { headers })
        const { blockers } = await response.json()
        return blockers.filter(row => row.trace_id === traceId).length
      }).toBe(4)
    } finally {
      subscription.release()
    }
    expect(traceId).toBeTruthy()
    const path = `/trace/sessions/${traceId}`
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', message => {
      if (message.type() === 'error') errors.push(message.text())
    })

    try {
      await expect(page.locator('.blocker-banner')).toContainText('of 4')
      await page.goto(path)
      const command = inline(page, 'command')
      const network = inline(page, 'network')
      const file = inline(page, 'fileChange')
      const permissions = inline(page, 'permissions')
      await expect(command).toContainText("printf '%s' 'a b' | wc -c")
      await expect(command).toContainText('/workspace')
      await expect(command).toContainText('Execute outside the workspace sandbox')
      await expect(network).toContainText('example.test')
      await expect(network).toContainText('https')
      await expect(action(network, 'Deny')).toHaveCount(0)
      await expect(file).toContainText('Update the output file')
      await expect(file).toContainText('暂不支持授予会话范围的目录权限')
      await expect(file.getByText('/workspace', { exact: true })).toBeVisible()
      await expect(action(file, 'Allow')).toHaveCount(0)
      await expect(permissions.getByText('Network access')).toBeVisible()
      await expect(permissions.getByText('Read', { exact: true })).toBeVisible()
      await expect(permissions).toContainText('/workspace/in')
      await expect(permissions.getByText('Write', { exact: true })).toBeVisible()
      await expect(permissions).toContainText('/workspace/out/*.txt')
      await expect(permissions).toContainText('These permissions apply to this turn only.')

      await page.reload()
      await expect(page.getByTestId('inline-request')).toHaveCount(4)
      const other = await context.newPage()
      await other.goto(path)
      await expect(other.getByTestId('inline-request')).toHaveCount(4)

      await page.locator('.blocker-banner').getByRole('button', { name: /^Answer/ }).click()
      const dialog = page.getByRole('dialog')
      await showScope(dialog, 'command')
      await expect(dialog).toContainText("printf '%s' 'a b' | wc -c")
      await showScope(dialog, 'network')
      await expect(dialog).toContainText('example.test')
      await expect(dialog).toContainText('https')
      await showScope(dialog, 'fileChange')
      await expect(dialog).toContainText('Update the output file')
      await expect(action(dialog, 'Allow')).toHaveCount(0)
      await showScope(dialog, 'permissions')
      await expect(dialog).toContainText('/workspace/out/*.txt')
      await page.keyboard.press('Escape')

      const decision = await holdRequest(page, decideRoute)
      try {
        await answer(command, 'Allow')
        await decision.pending
        await expect(action(command, 'Sending…')).toBeDisabled()
        await page.locator('.blocker-banner').getByRole('button', { name: /^Answer/ }).click()
        await showScope(dialog, 'command')
        await expect(action(dialog, 'Allow')).toBeDisabled()
        await expect(action(dialog, 'Deny')).toBeDisabled()
        await page.keyboard.press('Escape')
      } finally {
        decision.release()
      }
      await expect(command).toHaveCount(0)
      await expect(inline(other, 'command')).toHaveCount(0)
      await expect(file).toContainText('/workspace/output.txt')
      await expect(inline(other, 'fileChange')).toContainText('/workspace/output.txt')
      await expect(action(network, 'Allow')).toBeEnabled()

      await answer(file, 'Deny')
      await expect(file).toHaveCount(0)
      await expect(network).toHaveCount(0)
      await expect(inline(other, 'network')).toHaveCount(0)
      await expect(inline(other, 'permissions')).toBeVisible()
      await answer(permissions, 'Deny')
      await expect(inline(other, 'permissions')).toHaveCount(0)

      const replies = () => readFileSync(join(cwd, 'wire.jsonl'), 'utf8').trim()
        .split('\n').map(line => JSON.parse(line))
        .filter(message => 'result' in message)
        .map(({ id, result }) => [id, result])
      await expect.poll(replies).toEqual([
        ['7', { decision: 'accept' }],
        ['edit', { decision: 'decline' }],
        [9, { permissions: {}, scope: 'turn' }],
      ])
      expect(errors).toEqual([])
    } finally {
      await post(page, headers, `agent-runs/${traceId}/stop`)
    }
  })
}

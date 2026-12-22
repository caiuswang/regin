import { execFileSync } from 'node:child_process'
import { mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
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

test('test_f218_codex_approval_in_session [direct]', async ({ page, context }) => {
  await verifyApprovals(page, context, 'direct')
})

test('test_f218_codex_approval_in_session [task]', async ({ page, context }) => {
  await verifyApprovals(page, context, 'task')
})

const shellCommand = "printf '%s' 'a b' | wc -c"
const commandCards = page => page.getByTestId('codex-command-card')
const commandStatus = card => card.getByTestId('codex-command-status')

async function fixtureSession(page, verify, fixture = 'command') {
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const headers = { Authorization: `Bearer ${token}` }
  const cwd = join(SCRATCH_DIR, `f218-command-${randomUUID()}`)
  mkdirSync(cwd)
  writeFileSync(join(cwd, '.f218-codex-fixture'), fixture)
  const started = new Date().toISOString()
  const traceId = await launch(page, headers, 'direct', cwd)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  page.on('console', message => {
    if (message.type() === 'error') errors.push(message.text())
  })
  try {
    await page.goto(`/trace/sessions/${traceId}`)
    await verify({ traceId, cwd, headers, started })
    expect(errors).toEqual([])
  } finally {
    await post(page, headers, `agent-runs/${traceId}/stop`)
  }
}

async function verifyQuestion(page, live = false) {
  await fixtureSession(page, async ({ cwd, traceId }) => {
    if (live) {
      await page.goto(`/live/${traceId}`)
      await page.getByTestId('live-now-options').click()
    }
    const card = page.getByTestId('inline-request')
    const submit = card.getByTestId('inline-request-submit')
    await expect(card.getByText('Which mode?')).toBeVisible()
    await expect(card.getByTestId('blocker-stage-free')).toHaveCount(0)
    await card.getByRole('radio', { name: 'Thorough' }).click()
    await card.getByTestId('blocker-next').click()
    const input = card.getByTestId('blocker-free-input')
    await expect(input).toHaveAttribute('type', 'password')
    await expect(submit).toBeDisabled()
    await input.fill('private test note')
    await expect(card.getByTestId('blocker-summary')).not.toContainText('private test note')
    await submit.click()
    await expect(card).toHaveCount(0)
    const wire = readFileSync(join(cwd, 'wire.jsonl'), 'utf8').trim().split('\n').map(JSON.parse)
    expect(wire.find(message => message.id === 'question')?.result).toEqual({
      answers: {
        mode: { answers: ['Thorough'] },
        note: { answers: ['user_note: private test note'] },
      },
    })
  }, 'input')
}

test('test_codex_user_input_in_session', async ({ page }) => verifyQuestion(page))
test('test_codex_user_input_in_live', async ({ page }) => verifyQuestion(page, true))

test('test_f218_command_execution_in_session', async ({ page }) => {
  await fixtureSession(page, async ({ traceId, cwd, headers, started }) => {
    const primary = commandCards(page).filter({ hasText: shellCommand })
    const other = commandCards(page).filter({ hasText: 'Command unknown' })
    await expect(commandStatus(primary)).toHaveText('Waiting for approval')
    await expect(commandStatus(other)).toHaveText('Running')
    await expect(page.locator('.spine-live-tool')).toHaveText(shellCommand)
    importCommands(cwd, traceId, started)
    await page.getByRole('button', { name: /Reload/ }).click()
    await expect(page.locator('.conversation-feed').getByText('Track the commands', { exact: true })).toBeVisible()
    await expect(page.locator('.event-spine').getByTestId('codex-command-card')).toHaveCount(2)
    await expect(commandStatus(primary)).toHaveText('Waiting for approval')
    await primary.locator('summary').click()
    await other.locator('summary').click()
    await expect(primary.getByText(shellCommand, { exact: true }).last()).toBeVisible()
    await expect(primary.getByText('/workspace', { exact: true })).toBeVisible()
    await expect(primary.getByText('interim-a-part-two', { exact: true })).toBeVisible()
    await expect(other.getByText('first-b second-b', { exact: true })).toBeVisible()
    await post(page, headers, `sessions/${traceId}/bridge-send`, { text: 'Stream another chunk' })
    await expect(other.getByText('first-b second-b-live', { exact: true })).toBeVisible()

    await answer(inline(page, 'command'), 'Allow')
    await expect(commandStatus(primary)).toHaveText('Running')
    await post(page, headers, `sessions/${traceId}/bridge-send`, { text: 'Complete the commands' })
    await expect(commandStatus(primary)).toHaveText('Completed')
    await expect(commandStatus(other)).toHaveText('Failed')
    await expect(primary.getByText('Exit code 0', { exact: true })).toBeVisible()
    await expect(primary.getByText('final-a', { exact: true })).toBeVisible()
    await expect(primary).not.toContainText(/interim-a|late output/)
    await expect(other.getByText('Exit code 9', { exact: true })).toBeVisible()
    await expect(other.getByText('first-b second-b-live', { exact: true })).toBeVisible()
  })
})

function importCommands(cwd, traceId, started, withResults = false) {
  const path = join(cwd, 'rollout.jsonl')
  const record = (type, payload) => ({ timestamp: new Date().toISOString(), type, payload })
  const completed = (id, turn, output) => record('event_msg', {
    type: 'item_completed', thread_id: traceId, turn_id: turn,
    item: { type: 'CommandExecution', id, command: ['/bin/zsh', '-lc', shellCommand],
      cwd: '/workspace', status: 'completed', exit_code: 0, aggregated_output: output },
  })
  const records = [
    record('session_meta', { id: traceId, cwd }),
    { timestamp: started, type: 'event_msg', payload: {
      type: 'item_completed', thread_id: traceId, turn_id: 'turn-1',
      item: { type: 'UserMessage', id: 'prompt-1', content: [{ type: 'text', text: 'Track the commands' }] },
    } },
    { timestamp: started, type: 'event_msg', payload: {
      type: 'item_completed', thread_id: traceId, turn_id: 'turn-1',
      item: { type: 'Reasoning', id: 'reasoning-1', summary_text: [] },
    } },
  ]
  if (withResults) records.push(completed('job-a', 'turn-1', 'rollout-a'),
    completed('job-c', 'turn-1', 'rollout-c'))
  writeFileSync(path, records.map(entry => JSON.stringify(entry)).join('\n') + '\n')
  const root = resolve(import.meta.dirname, '../..')
  execFileSync(resolve(root, '.venv/bin/python'), ['-c', `
import sys
from lib.trace.transcript_import import import_session
from lib.providers.codex import CodexProvider
sid, errors = import_session(CodexProvider(), sys.argv[1])
assert sid and not errors, (sid, errors)
`, path], { cwd: root, env: { ...process.env, REGIN_TURN_TRACE_STATE_DIR: join(cwd, 'seen') } })
}

test('test_f218_command_transcript_handoff', async ({ page }) => {
  await fixtureSession(page, async ({ traceId, cwd, started }) => {
    const matches = commandCards(page).filter({ hasText: shellCommand })
    await expect(matches).toHaveCount(1)
    await expect(commandStatus(matches)).toHaveText('Waiting for approval')
    importCommands(cwd, traceId, started, true)
    const reload = page.getByRole('button', { name: /Reload/ })
    await reload.click()
    await expect(matches).toHaveCount(2)
    await expect(commandStatus(matches)).toHaveText(['Completed', 'Completed'])
    await expect(reload).toBeEnabled()
    await page.reload()
    await expect(matches).toHaveCount(2)
    await expect(commandStatus(matches)).toHaveText(['Completed', 'Completed'])
    for (const card of await matches.all()) {
      await card.locator('summary').click()
    }
    await expect(matches.filter({ hasText: 'rollout-a' })).toHaveCount(1)
    await expect(matches.filter({ hasText: 'rollout-c' })).toHaveCount(1)
    await expect(matches.getByText('Exit code 0', { exact: true })).toHaveCount(2)
  })
})

async function verifyApprovals(page, context, source) {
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
}

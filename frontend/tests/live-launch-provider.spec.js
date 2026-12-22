/**
 * Feature #140 S6 — the /live launch sheet picks a provider the way the arm
 * sheets do (S4): launch-options' `providers` drive the picker, the fields
 * follow what the picked provider declares, and the body carries `provider`
 * with nothing it does not declare (Invariant 4). A resume pick runs on the
 * session's own provider, which the picker row names.
 *
 * Browser side only; the route is pinned in tests/web/test_live_launch_provider.py.
 */
import { test, expect } from './auth-fixture.js'
import { randomUUID } from 'node:crypto'
import { settle } from './helpers/overflow.js'

test.use({ viewport: { width: 375, height: 667 } })

const ALL = ['model', 'permission_mode', 'effort']
const CLAUDE = {
  id: 'claude', display_name: 'Claude Code', binary: 'claude', available: true,
  launch_modes: ['sdk', 'tmux'], fields: { sdk: ALL, tmux: ALL },
  labels: { sdk: 'Agent SDK', tmux: 'tmux' },
  models: [{ id: 'claude-opus-5', label: 'claude-opus-5', efforts: ['high'], default_effort: '' }],
  default_model: '',
  permission_modes: ['default', 'acceptEdits'], default_permission_mode: 'default',
}
// A provider that declares only a model, which is what kimi was before F206.
const KIMI = {
  id: 'kimi', display_name: 'Kimi Code', binary: 'kimi', available: true,
  launch_modes: ['sdk'], fields: { sdk: ['model'] }, labels: { sdk: 'ACP' },
  models: [], default_model: '', permission_modes: [], default_permission_mode: '',
}
const OTHER = {
  id: 'othercli', display_name: 'Other CLI', binary: 'othercli', available: false,
  launch_modes: ['sdk'], fields: { sdk: [] }, labels: {}, models: [], default_model: '',
  permission_modes: [], default_permission_mode: '',
}

const OPTIONS = {
  enabled: true, cwds: ['/Users/dev/repo-a'],
  permission_modes: ['default', 'acceptEdits'], default_permission_mode: 'default',
  default_model: '', models: ['claude-opus-5'], efforts: ['high'], default_effort: '',
  gating_active: false, terminal_available: true,
}

const KIMI_ROW = {
  session_id: 'session_kimi0001', title: 'a kimi session', cwd: '/Users/dev/repo-a',
  last_seen: '2026-10-01T10:00:00', prompts: 2, kind: 'session', run_trace_id: '',
  model: '', provider: 'kimi',
}

async function postSession(page) {
  const traceId = randomUUID()
  const sfx = traceId.slice(0, 8)
  const res = await page.request.post('/api/session-spans', {
    data: [{ trace_id: traceId, span_id: `prompt-${sfx}`, parent_id: null, name: 'prompt',
      start_time: new Date().toISOString(),
      attributes: { text: `PROVIDER_FIXTURE_${sfx}`, is_test: true } }],
  })
  expect(res.ok()).toBeTruthy()
  return traceId
}

async function openSheet(page, { providers = [CLAUDE, KIMI, OTHER], rows = [], surface = 'live' } = {}) {
  const posted = []
  await page.route('**/api/agent-runs', async (route) => {
    posted.push(route.request().postDataJSON())
    await route.fulfill({ json: { launched: true, trace_id: 'session_fake0001' } })
  })
  await page.route('**/api/agent-runs/launch-options', route =>
    route.fulfill({ json: { ...OPTIONS, providers } }))
  await page.route('**/api/agent-runs/resumable*', route =>
    route.fulfill({ json: { sessions: rows } }))
  if (surface === 'sessions') {
    await page.goto('/trace/sessions')
    await page.getByTestId('new-session-open').click()
  } else {
    const traceId = await postSession(page)
    await page.goto(`/live/${traceId}`)
    await settle(page)
    await page.getByTestId('live-launch-btn').click()
  }
  await settle(page)
  return posted
}

async function pick(page, testid, label) {
  await page.getByTestId(testid).click()
  await page.getByRole('option', { name: label, exact: true }).click()
  await settle(page)
}

test('test_live_launch_sheet_offers_provider', async ({ page }) => {
  const posted = await openSheet(page)

  const picker = page.getByTestId('live-launch-provider')
  await expect(picker).toContainText('Claude Code')
  await picker.click()
  await expect(page.getByRole('option', { name: 'Kimi Code', exact: true })).toBeEnabled()
  await expect(page.getByRole('option', { name: 'Other CLI — othercli not on PATH' }))
    .toHaveAttribute('data-disabled', /.*/)
  await page.getByRole('option', { name: 'Kimi Code', exact: true }).click()
  await settle(page)

  // Kimi declares model only: Claude's vocabulary is not offered.
  await expect(page.getByTestId('live-launch-mode')).toHaveCount(0)
  await expect(page.getByTestId('live-launch-effort')).toHaveCount(0)
  await page.getByTestId('live-launch-model').click()
  await expect(page.getByRole('option', { name: 'claude-opus-5' })).toHaveCount(0)
  await page.getByRole('option', { name: 'custom…' }).click()
  await page.getByTestId('live-launch-model-custom').fill('kimi-code/k3')
  await page.getByTestId('live-launch-prompt').fill('hello kimi')
  await page.getByTestId('live-launch-go').click()
  await settle(page)

  expect(posted).toHaveLength(1)
  expect(posted[0].provider).toBe('kimi')
  expect(posted[0].model).toBe('kimi-code/k3')
  expect(posted[0]).not.toHaveProperty('permission_mode')
  expect(posted[0]).not.toHaveProperty('effort')
})

test('switching provider drops the model picked for the other CLI', async ({ page }) => {
  const posted = await openSheet(page)

  await pick(page, 'live-launch-model', 'claude-opus-5')
  await pick(page, 'live-launch-provider', 'Kimi Code')
  await page.getByTestId('live-launch-go').click()
  await settle(page)

  expect(posted[0].provider).toBe('kimi')
  expect(posted[0]).not.toHaveProperty('model')
})

test('a claude launch body is what it was before providers', async ({ page }) => {
  const posted = await openSheet(page)

  await pick(page, 'live-launch-model', 'claude-opus-5')
  await pick(page, 'live-launch-mode', 'acceptEdits')
  await page.getByTestId('live-launch-go').click()
  await settle(page)

  // No provider key unless one was picked: the server defaults to claude (D1).
  expect(posted[0]).not.toHaveProperty('provider')
  expect(posted[0].model).toBe('claude-opus-5')
  expect(posted[0].permission_mode).toBe('acceptEdits')
})

test('a resume pick runs on the session\'s own provider', async ({ page }) => {
  const posted = await openSheet(page, { rows: [KIMI_ROW] })

  await page.getByTestId('live-launch-resume-open').click()
  await settle(page)
  await page.getByTestId('live-resume-row').click()
  await settle(page)

  const picker = page.getByTestId('live-launch-provider')
  await expect(picker).toContainText('Kimi Code')
  await expect(picker).toBeDisabled()
  await expect(page.getByTestId('live-launch-mode')).toHaveCount(0)
  await page.getByTestId('live-launch-go').click()
  await settle(page)

  expect(posted[0].resume).toBe('session_kimi0001')
  expect(posted[0].provider).toBe('kimi')
})

test('dropping a resume pick restores the provider it overwrote', async ({ page }) => {
  await openSheet(page, { rows: [KIMI_ROW] })

  await page.getByTestId('live-launch-resume-open').click()
  await settle(page)
  await page.getByTestId('live-resume-row').click()
  await settle(page)
  await page.getByTestId('live-launch-resume-clear').click()
  await settle(page)

  await expect(page.getByTestId('live-launch-provider')).toContainText('Claude Code')
  await expect(page.getByTestId('live-launch-provider')).toBeEnabled()
  await expect(page.getByTestId('live-launch-mode')).toBeVisible()
})

test('a terminal launch is claude\'s pane, so it offers no provider', async ({ page }) => {
  await openSheet(page)

  await pick(page, 'live-launch-provider', 'Kimi Code')
  await page.getByTestId('live-launch-kind').getByText('Terminal', { exact: true }).click()
  await settle(page)

  await expect(page.getByTestId('live-launch-provider')).toHaveCount(0)
  await expect(page.getByTestId('live-launch-mode')).toBeVisible()
})

const KIMI_F206 = {
  ...KIMI,
  fields: { sdk: ALL, tmux: ['model'] },
  models: [
    { id: 'kimi-code/k3', label: 'K3', efforts: ['low', 'high'], default_effort: 'high' },
    { id: 'kimi-code/hs', label: 'Highspeed', efforts: [], default_effort: '' },
  ],
  default_model: 'kimi-code/hs',
  permission_modes: ['yolo', 'plan'], default_permission_mode: 'yolo',
}

test('switching provider clears an effort and mode the new one does not declare', async ({ page }) => {
  const posted = await openSheet(page, { providers: [CLAUDE, KIMI_F206] })

  await pick(page, 'live-launch-effort', 'high')
  await pick(page, 'live-launch-mode', 'acceptEdits')
  await pick(page, 'live-launch-provider', 'Kimi Code')
  // Kimi's default model has no effort knob.
  await expect(page.getByTestId('live-launch-effort')).toHaveCount(0)
  await pick(page, 'live-launch-model', 'K3')
  await expect(page.getByTestId('live-launch-effort')).toBeVisible()
  await page.getByTestId('live-launch-prompt').fill('hello kimi')
  await page.getByTestId('live-launch-go').click()
  await settle(page)

  expect(posted[0]).toMatchObject({ provider: 'kimi', model: 'kimi-code/k3' })
  expect(posted[0]).not.toHaveProperty('effort')
  expect(posted[0]).not.toHaveProperty('permission_mode')
})

for (const surface of ['live', 'sessions']) {
  test(`Codex launch from ${surface} sends the selected speed and reasoning summary`, async ({ page }) => {
    const codex = {
      ...CLAUDE,
      id: 'codex', display_name: 'OpenAI Codex', binary: 'codex',
      launch_modes: ['sdk'],
      fields: { sdk: [...ALL, 'service_tier', 'reasoning_summary'] },
      turn_options: { service_tier: ['default', 'priority'], reasoning_summary: ['concise', 'none'] },
    }
    const posted = await openSheet(page, { providers: [CLAUDE, codex], surface })

    await expect(page.getByTestId('live-launch-service_tier')).toHaveCount(0)
    await pick(page, 'live-launch-provider', 'OpenAI Codex')
    await pick(page, 'live-launch-service_tier', 'Fast')
    await pick(page, 'live-launch-reasoning_summary', 'Concise')
    await page.getByTestId('live-launch-prompt').fill('check Codex options')
    await page.getByTestId('live-launch-go').click()
    await expect.poll(() => posted[0]).toMatchObject({
      provider: 'codex', service_tier: 'priority', reasoning_summary: 'concise',
    })
  })
}

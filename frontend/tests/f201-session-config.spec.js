/**
 * Session settings in the trace header (F201 S2): each field renders the
 * capability the server derived from the channel holding the session — live,
 * applies-on-resume, or read-only — and a live apply shows a value as
 * effective only once the server acknowledged it.
 *
 * Which channel can set what is pinned server-side
 * (`tests/agent_sdk/test_session_config.py`); an E2E run cannot stand up a
 * live SDK or ACP run, so the config endpoint is the premise here.
 */
import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

const at = i => `2026-05-08T12:00:${String(i).padStart(2, '0')}`

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

async function seed(page, mapPatch = {}) {
  const traceId = randomUUID()
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  expect((await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` },
    data: [
      { trace_id: traceId, span_id: `p-${traceId}`, parent_id: null, name: 'prompt',
        start_time: at(0), attributes: { text: 'configure me', is_test: true } },
      { trace_id: traceId, span_id: `a-${traceId}`, parent_id: `p-${traceId}`,
        name: 'assistant_response', start_time: at(1), duration_ms: 500,
        attributes: { text: 'ok', is_test: true } },
    ],
  })).ok()).toBeTruthy()
  if (Object.keys(mapPatch).length) {
    await page.route(`**/api/sessions/${traceId}/map*`, async (route) => {
      const res = await route.fetch()
      await route.fulfill({ response: res, json: { ...(await res.json()), ...mapPatch } })
    })
  }
  return traceId
}

const setting = (key, effective, mode, extra = {}) => ({ key, effective, mode, ...extra })

function config(traceId, live, settings) {
  return { trace_id: traceId, provider: 'claude', live, settings }
}

async function openPanel(page, traceId) {
  await page.goto(`/trace/sessions/${traceId}?view=conversation`)
  const toggle = page.getByTestId('session-config-toggle')
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('session-config-panel')).toBeVisible()
}

const row = (page, key) => page.getByTestId(`session-config-${key}`)

async function pick(page, key, value) {
  await row(page, key).getByTestId('session-config-select').click()
  await page.getByRole('option', { name: value, exact: true }).click()
}

test('test_configuration_capabilities_are_truthful', async ({ page }) => {
  const traceId = await seed(page, {
    ended_at: at(2), bridge_reachable: false, resumable: true,
    cwd: '/tmp/repo', model: 'claude-opus-5',
  })
  const configPosts = []
  await page.route(`**/api/sessions/${traceId}/config`, async (route) => {
    if (route.request().method() === 'POST') {
      configPosts.push(route.request().postDataJSON())
      return route.fulfill({ json: { applied: false, detail: 'unexpected' } })
    }
    return route.fulfill({ json: config(traceId, false, [
      setting('model', null, 'resume', { choices: ['opus', 'sonnet'] }),
      setting('effort', 'high', 'resume', { choices: ['low', 'high'] }),
      setting('permission_mode', null, 'readonly', { reason: 'not_supported' }),
    ]) })
  })
  let launched = null
  await page.route('**/api/agent-runs', async (route) => {
    launched = route.request().postDataJSON()
    await route.fulfill({ json: { launched: false, detail: 'stub' } })
  })

  await openPanel(page, traceId)

  // Unknown where the server had no value; each field states its capability.
  await expect(row(page, 'model').getByTestId('session-config-effective')).toHaveText('Unknown')
  await expect(row(page, 'model')).toHaveAttribute('data-mode', 'resume')
  await expect(row(page, 'model')).toContainText('Applies on resume')
  await expect(row(page, 'effort').getByTestId('session-config-effective')).toHaveText('high')
  await expect(row(page, 'permission_mode')).toHaveAttribute('data-mode', 'readonly')
  await expect(row(page, 'permission_mode').getByTestId('session-config-reason'))
    .toContainText('does not expose')
  await expect(row(page, 'permission_mode').getByTestId('session-config-select')).toHaveCount(0)
  // No Apply anywhere: nothing here can change the running process.
  await expect(page.getByTestId('session-config-apply')).toHaveCount(0)

  // A resume draft stays a draft: the effective value does not move, no
  // config write is sent, and only the resume launch carries it.
  await pick(page, 'model', 'sonnet')
  await expect(row(page, 'model').getByTestId('session-config-effective')).toHaveText('Unknown')
  await expect(page.getByTestId('resume-settings-draft')).toContainText('sonnet')
  await page.getByTestId('resume-session-button').click()
  await expect.poll(() => launched).not.toBeNull()
  expect(launched).toMatchObject({ resume: traceId, model: 'sonnet' })
  expect(configPosts).toEqual([])

  // The draft is this session's alone.
  const other = await seed(page)
  await page.route(`**/api/sessions/${other}/config`, route => route.fulfill({
    json: config(other, false, [setting('model', null, 'resume', { choices: ['opus', 'sonnet'] })]),
  }))
  await openPanel(page, other)
  await expect(row(page, 'model').getByTestId('session-config-select')).toContainText('Keep current')
})

test('test_configuration_acknowledgement_and_failure', async ({ page }) => {
  const traceId = await seed(page)
  let effective = 'opus'
  const posts = []
  let release
  await page.route(`**/api/sessions/${traceId}/config`, async (route) => {
    const live = () => config(traceId, true, [
      setting('model', effective, 'live', { choices: ['opus', 'sonnet'] }),
      setting('effort', null, 'resume', { choices: ['low', 'high'] }),
      setting('permission_mode', 'default', 'live', { choices: ['default', 'plan'] }),
    ])
    if (route.request().method() !== 'POST') return route.fulfill({ json: live() })
    const body = route.request().postDataJSON()
    posts.push(body)
    if (posts.length === 1) {
      return route.fulfill({ json: { applied: false, detail: 'model switch refused', config: live(), scope: 'session' } })
    }
    await new Promise(r => { release = r })
    effective = body.value
    return route.fulfill({ json: { applied: true, detail: 'applied', config: live(), scope: 'session' } })
  })

  await openPanel(page, traceId)
  const model = row(page, 'model')
  const apply = model.getByTestId('session-config-apply')
  await expect(model).toContainText('this session only')
  await expect(apply).toBeDisabled()

  await pick(page, 'model', 'sonnet')
  await apply.click()
  // Refused: effective unchanged, draft and error kept, retry possible.
  await expect(model.getByTestId('session-config-error')).toHaveText('model switch refused')
  await expect(model.getByTestId('session-config-effective')).toHaveText('opus')
  await expect(model.getByTestId('session-config-select')).toContainText('sonnet')
  await expect(apply).toBeEnabled()

  // In flight: no duplicate apply, and the draft is not shown as effective.
  await apply.click()
  await expect(apply).toBeDisabled()
  await expect(row(page, 'permission_mode').getByTestId('session-config-apply')).toBeDisabled()
  await expect(model.getByTestId('session-config-effective')).toHaveText('opus')
  // Closing and reopening the panel mid-flight must not re-arm Apply.
  const toggle = page.getByTestId('session-config-toggle')
  await toggle.click()
  await toggle.click()
  await expect(row(page, 'model').getByTestId('session-config-select')).toBeDisabled()
  await expect(row(page, 'model').getByTestId('session-config-apply')).toBeDisabled()
  await expect(row(page, 'model').getByTestId('session-config-apply')).toHaveText('Applying…')
  await expect.poll(() => typeof release).toBe('function')
  release()

  await expect(model.getByTestId('session-config-effective')).toHaveText('sonnet')
  await expect(model.getByTestId('session-config-notice')).toContainText('sonnet')
  expect(posts).toEqual([{ key: 'model', value: 'sonnet' }, { key: 'model', value: 'sonnet' }])
})

for (const surface of ['trace', 'live']) {
  test(`Codex speed remains effective until a scheduled change is used in ${surface}`, async ({ page }) => {
    const traceId = await seed(page, { agent_kind: 'codex', sdk_owned: true })
    await page.addInitScript(() => {
      window.EventSource = class extends window.EventSource {
        constructor(url, opts) {
          super(url, opts)
          window.sessionConfigStream = this
        }
      }
    })
    const posts = []
    let effective = 'priority'
    let pending = null
    await page.route(`**/api/sessions/${traceId}/config`, route => {
      const changed = route.request().method() === 'POST'
      if (changed) {
        const update = route.request().postDataJSON()
        posts.push(update)
        pending = update.value
      }
      const data = {
        ...config(traceId, true, [
          setting('service_tier', effective, 'next_turn', {
            choices: ['default', 'priority'], pending,
          }),
        ]),
        provider: 'codex',
      }
      return route.fulfill({ json: changed ? { applied: true, config: data } : data })
    })

    if (surface === 'live') {
      await page.goto(`/live/${traceId}`)
      await page.getByTestId('live-config-btn').click()
    } else {
      await openPanel(page, traceId)
    }
    const speed = row(page, 'service_tier')
    await expect(speed.getByTestId('session-config-effective')).toHaveText('Fast')
    await pick(page, 'service_tier', 'Standard')
    const apply = speed.getByRole('button', { name: 'Apply on next turn' })
    await apply.click()
    await expect(apply).toBeDisabled()
    await expect(speed).toContainText('Standard is scheduled for the next turn.')
    await expect(speed.getByTestId('session-config-effective')).toHaveText('Fast')
    await pick(page, 'service_tier', 'Fast')
    effective = pending
    pending = null
    await page.evaluate(id => window.sessionConfigStream.dispatchEvent(new MessageEvent(
      'session_config_changed', { data: JSON.stringify({ trace_id: id }) },
    )), traceId)
    await expect(speed.getByTestId('session-config-effective')).toHaveText('Standard')
    await expect(speed.getByRole('status')).toHaveCount(0)
    await expect(speed.getByTestId('session-config-select')).toContainText('Fast')
    expect(posts).toEqual([{ key: 'service_tier', value: 'default' }])
  })
}

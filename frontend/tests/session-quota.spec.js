import { test, expect } from './auth-fixture.js'
import { randomUUID } from 'node:crypto'

async function openQuota(page, initial, mutation = null, loadStatus = 200) {
  const traceId = randomUUID()
  await page.request.post('/api/session-spans', { data: [{
    trace_id: traceId, span_id: `prompt-${traceId}`, name: 'prompt',
    start_time: '2026-11-03T10:00:00Z', end_time: '2026-11-03T10:00:01Z',
    status_code: 'OK', attributes: { text: 'quota fixture prompt', is_test: true },
  }] })
  let usage = { state: 'limited', provider: 'kimi', limit_kind: 'weekly',
    reset_at: '2020-01-01T11:20:00Z', reset_timezone: 'Asia/Dubai',
    retry_consent: 'declined', retry_state: 'none', ...initial }
  const writes = []
  await page.route(`**/api/sessions/${traceId}/quota`, async route => {
    if (route.request().method() === 'PUT') {
      const body = route.request().postDataJSON()
      writes.push(body)
      if (typeof mutation === 'function') return mutation(route, usage)
      if (mutation) return route.fulfill({ status: 409, json: { error: mutation } })
      usage = { ...usage, retry_consent: body.enabled ? 'enabled' : 'cancelled',
        retry_state: body.enabled ? 'scheduled' : 'none' }
    }
    return route.fulfill({ status: loadStatus, json: loadStatus === 200 ? usage : { error: 'not found' } })
  })
  const quotaResponse = page.waitForResponse(response => response.url().endsWith(`/sessions/${traceId}/quota`))
  await page.goto(`/trace/sessions/${traceId}`)
  await quotaResponse
  await expect(page.getByText('quota fixture prompt').first()).toBeVisible()
  return { traceId, writes, update: value => { usage = { ...usage, ...value } } }
}

test('quota consent starts unchecked even after reset time; enable and cancel persist', async ({ page }) => {
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  page.on('console', message => { if (message.type() === 'error') errors.push(message.text()) })
  const { writes } = await openQuota(page)
  const status = page.getByTestId('session-quota-status')
  await expect(status).toContainText('kimi weekly limit reached')
  await expect(status).toContainText('Asia/Dubai')
  const control = status.getByRole('checkbox', { name: 'Retry automatically when available' })
  await expect(control).not.toBeChecked()
  expect(writes).toEqual([])
  await control.check()
  await expect(status).toContainText('One retry scheduled')
  await control.uncheck()
  await expect(control).not.toBeChecked()
  expect(writes).toEqual([{ enabled: true }, { enabled: false }])
  expect(errors).toEqual([])
})

test('unknown reset offers manual retry; recovery requires fresh server state', async ({ page }) => {
  const { writes, update } = await openQuota(page, { reset_at: null })
  const status = page.getByTestId('session-quota-status')
  await expect(status).toContainText('Reset time unavailable. Retry manually')
  await expect(status.getByRole('checkbox')).toHaveCount(0)
  expect(writes).toEqual([])
  update({ state: 'reset' })
  await page.getByRole('button', { name: 'Reload' }).first().click()
  await expect(status).toHaveCount(0)
})

test('refused consent retains unchecked control and shows server refusal', async ({ page }) => {
  await openQuota(page, {}, 'No preserved prompt is available')
  const status = page.getByTestId('session-quota-status')
  const control = status.getByRole('checkbox')
  await control.click()
  await expect(status.getByRole('alert')).toContainText('No preserved prompt is available')
  await expect(control).not.toBeChecked()
})

test('quota status fits narrow screens', async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 })
  await openQuota(page)
  const status = page.getByTestId('session-quota-status')
  await expect(status).toBeVisible()
  const bounds = await status.boundingBox()
  expect(bounds.x).toBeGreaterThanOrEqual(0)
  expect(bounds.x + bounds.width).toBeLessThanOrEqual(375)
})

for (const loadStatus of [200, 404]) {
  test(`ordinary sessions reserve no quota panel when status request returns ${loadStatus}`, async ({ page }) => {
    await openQuota(page, { state: 'unknown' }, null, loadStatus)
    await expect(page.getByTestId('session-quota-status')).toHaveCount(0)
    await expect(page.getByText('Reload quota status')).toHaveCount(0)
  })
}


test('switching sessions while consent is saving loads the new quota', async ({ page }) => {
  let release
  const held = new Promise(resolve => { release = resolve })
  let started
  const saving = new Promise(resolve => { started = resolve })
  await openQuota(page, {}, async (route, usage) => {
    started()
    await held
    await route.fulfill({ json: { ...usage, retry_consent: 'enabled', retry_state: 'scheduled' } })
  })
  await page.getByTestId('session-quota-status').getByRole('checkbox').click()
  await saving
  const nextId = randomUUID()
  await page.request.post('/api/session-spans', { data: [{
    trace_id: nextId, span_id: `prompt-${nextId}`, name: 'prompt',
    start_time: '2026-11-03T10:00:00Z', status_code: 'OK',
    attributes: { text: 'second quota session', is_test: true },
  }] })
  await page.route(`**/api/sessions/${nextId}/quota`, route => route.fulfill({ json: {
    state: 'limited', provider: 'claude', limit_kind: 'five_hour',
    reset_at: null, retry_consent: 'declined', retry_state: 'none',
  } }))
  await page.evaluate(async id => {
    const { default: router } = await import('/src/router.js')
    await router.push(`/trace/sessions/${id}`)
  }, nextId)
  release()
  await expect(page.getByTestId('session-quota-status')).toContainText('claude 5-hour limit reached')
  await expect(page.getByTestId('session-quota-status').getByRole('checkbox')).toHaveCount(0)
})

test('new trace spans refresh quota through the session view', async ({ page }) => {
  const { traceId, update } = await openQuota(page)
  await expect(page.getByTestId('session-quota-status')).toContainText('limit reached')
  update({ state: 'reset' })
  await page.request.post('/api/session-spans', { data: [{
    trace_id: traceId, span_id: `response-${randomUUID()}`, name: 'assistant',
    start_time: new Date().toISOString(), end_time: new Date().toISOString(),
    status_code: 'OK', attributes: { text: 'provider accepted response', is_test: true },
  }] })
  await expect(page.getByTestId('session-quota-status')).toHaveCount(0, { timeout: 15000 })
})

test('recovery arriving during consent save is refreshed after saving', async ({ page }) => {
  let release
  const held = new Promise(resolve => { release = resolve })
  let started
  const saving = new Promise(resolve => { started = resolve })
  const { traceId, update } = await openQuota(page, {}, async (route, usage) => {
    started()
    await held
    await route.fulfill({ json: { ...usage, retry_consent: 'enabled' } })
  })
  await page.getByTestId('session-quota-status').getByRole('checkbox').click()
  await saving
  update({ state: 'reset' })
  await page.request.post('/api/session-spans', { data: [{
    trace_id: traceId, span_id: `prompt-${randomUUID()}`, name: 'prompt',
    start_time: new Date().toISOString(), status_code: 'OK',
    attributes: { text: 'manual recovery prompt', is_test: true },
  }] })
  await expect(page.getByText('manual recovery prompt').first()).toBeVisible({ timeout: 15000 })
  release()
  await expect(page.getByTestId('session-quota-status')).toHaveCount(0)
})

test('real manual response clears quota live and stays hidden after reload', async ({ page }) => {
  const traceId = randomUUID()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const post = spans => page.request.post('/api/session-spans', { data: spans.map(span => ({
    trace_id: traceId, status_code: 'OK', ...span,
  })) })
  await post([
    { span_id: 'prompt', name: 'prompt', start_time: '2026-11-03T10:00:00Z',
      attributes: { text: 'real quota fixture', agent_type: 'claude', is_test: true } },
    { span_id: 'limit', name: 'tool.failure', start_time: '2026-11-03T10:01:00Z',
      attributes: { error: "You've hit your 5-hour limit", agent_type: 'claude', is_test: true } },
  ])
  await page.goto(`/trace/sessions/${traceId}`)
  await expect(page.getByTestId('session-quota-status')).toContainText('limit reached')
  await post([
    { span_id: 'retry-prompt', name: 'prompt', start_time: '2026-11-04T10:00:00Z',
      attributes: { text: 'continue manually', agent_type: 'claude', is_test: true } },
    { span_id: 'success', name: 'assistant_response', start_time: '2026-11-04T10:01:00Z',
      attributes: { text: 'Successfully resumed', agent_type: 'claude', is_test: true } },
  ])
  await expect(page.getByText('Successfully resumed').first()).toBeVisible({ timeout: 15000 })
  await expect(page.getByTestId('session-quota-status')).toHaveCount(0)
  await page.reload()
  await expect(page.getByText('Successfully resumed').first()).toBeVisible()
  await expect(page.getByTestId('session-quota-status')).toHaveCount(0)
  expect(errors).toEqual([])
})

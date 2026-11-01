/**
 * Feature #193 §3 — the task page below its header: content left, properties
 * and run controls right, empty blocks collapsed, the schedule read as a
 * summary and edited in a sheet.
 */
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'
import { rowAction } from './helpers/rowAction.js'

const unique = (label) => `${label} ${Date.now()}-${Math.random().toString(36).slice(2, 7)}`

async function api(request, method, path, data) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  const res = await request[method](`${API_BASE}${path}`, {
    headers: { Authorization: `Bearer ${token}` }, data,
  })
  expect(res.ok(), `${method} ${path}: ${await res.text()}`).toBeTruthy()
  return res.json()
}

const zh = (page) => page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))

async function newTask(request, label) {
  const created = await api(request, 'post', '/api/tasks', { title: unique(label) })
  return (created.task ?? created).id
}

// A repeat needs launch settings, and autorun stays off so nothing launches.
// The cron fires once a year, so no scheduler pass starts it mid-test either.
async function scheduledTask(request, label) {
  const id = await newTask(request, label)
  await api(request, 'post', `/api/tasks/${id}/arm`, { autorun: false })
  await api(request, 'put', `/api/tasks/${id}/schedule`, { kind: 'cron', cron_expr: '0 9 1 1 *', tz: 'UTC' })
  return id
}

test.use({ viewport: { width: 1280, height: 900 } })

test('test_saved_schedule_shows_summary_only', async ({ page, request }) => {
  const id = await scheduledTask(request, 'f193 summary')
  await zh(page)
  await page.goto(`/tasks/${id}`)

  const card = page.getByTestId('task-schedule')
  await expect(card).toHaveAttribute('data-state', 'summary')
  await expect(card.getByTestId('task-schedule-state')).not.toBeEmpty()
  await expect(card.getByTestId('task-schedule-next')).toContainText('下次')
  await expect(page.getByTestId('task-schedule-mode-once')).toHaveCount(0)
  await expect(page.getByTestId('task-schedule-save')).toHaveCount(0)

  await card.getByTestId('task-schedule-edit').click()
  const sheet = page.getByTestId('task-schedule-editor')
  await expect(sheet).toBeVisible()
  await expect(sheet.getByTestId('task-schedule-mode-repeat')).toHaveAttribute('aria-pressed', 'true')
  await expect(sheet.getByTestId('task-schedule-save')).toBeVisible()
  await expect(sheet.getByTestId('task-schedule-upcoming')).toBeVisible()
})

test('test_cancel_edit_keeps_schedule', async ({ page, request }) => {
  const id = await scheduledTask(request, 'f193 cancel')
  await page.goto(`/tasks/${id}`)
  const state = page.getByTestId('task-schedule-state')
  await expect(state).not.toBeEmpty()
  const before = await state.textContent()

  const puts = []
  page.on('request', r => {
    if (r.method() === 'PUT' && r.url().endsWith(`/api/tasks/${id}/schedule`)) puts.push(r.url())
  })
  await page.getByTestId('task-schedule-edit').click()
  const sheet = page.getByTestId('task-schedule-editor')
  await sheet.getByTestId('task-schedule-mode-window').click()
  await sheet.getByTestId('task-schedule-start').fill('01:15')
  await sheet.getByTestId('task-schedule-cancel').click()

  await expect(sheet).toHaveCount(0)
  await expect(page.getByTestId('task-schedule')).toHaveAttribute('data-state', 'summary')
  await expect(state).toHaveText(before)
  expect(puts).toEqual([])

  // Re-opening seeds from what is saved, not from the abandoned draft.
  await page.getByTestId('task-schedule-edit').click()
  await expect(page.getByTestId('task-schedule-mode-repeat')).toHaveAttribute('aria-pressed', 'true')
})

test('test_remove_schedule_needs_confirm', async ({ page, request }) => {
  const id = await scheduledTask(request, 'f193 remove')
  await zh(page)
  await page.goto(`/tasks/${id}`)
  const card = page.getByTestId('task-schedule')
  await expect(card).toHaveAttribute('data-state', 'summary')

  // Dismissing the confirm leaves the schedule in place.
  await card.getByTestId('task-schedule-menu').click()
  await page.getByTestId('task-schedule-clear').click()
  const confirmBox = page.getByRole('alertdialog')
  await expect(confirmBox).toContainText('移除定时')
  await confirmBox.getByRole('button', { name: '取消' }).click()
  await expect(card).toHaveAttribute('data-state', 'summary')

  await card.getByTestId('task-schedule-menu').click()
  await page.getByTestId('task-schedule-clear').click()
  await page.getByRole('alertdialog').getByRole('button', { name: '移除定时' }).click()
  await expect(card).toHaveAttribute('data-state', 'empty')
  await expect(card.getByTestId('task-schedule-empty')).toContainText('未设置定时')
  await expect(card.getByTestId('task-schedule-set')).toBeVisible()
  const res = await request.get(`${API_BASE}/api/tasks/${id}/schedule`, {
    headers: { Authorization: `Bearer ${(await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()).token}` },
  })
  expect(res.status()).toBe(404)
})

test('test_body_first_attributes_in_sidebar', async ({ page, request }) => {
  const id = await newTask(request, 'f193 layout')
  await page.goto(`/tasks/${id}`)

  const main = page.getByTestId('task-main')
  await expect(main.locator(':scope > *').first()).toHaveAttribute('data-testid', 'task-body')
  const body = await page.getByTestId('task-body').boundingBox()
  for (const testid of ['task-facts', 'task-schedule', 'task-feature-card', 'launch-prompt-entry']) {
    const box = await page.getByTestId(testid).boundingBox()
    expect(box, testid).toBeTruthy()
    expect(box.x, `${testid} sits right of the body`).toBeGreaterThan(body.x + body.width - 1)
  }

  const facts = page.getByTestId('task-facts')
  await expect(facts.locator('dt')).toHaveCount(3)
  const meta = facts.getByTestId('task-meta')
  await expect(meta).toContainText(`#${id}`)
  const box = await meta.boundingBox()
  expect(box.height, 'source / created / updated share one line').toBeLessThan(28)
})

test('test_empty_blocks_collapse', async ({ page, request }) => {
  const id = await newTask(request, 'f193 empty')
  await zh(page)
  await page.goto(`/tasks/${id}`)
  const body = page.getByTestId('task-body')
  await expect(body).toBeVisible()

  await expect(page.getByTestId('task-image-gallery')).toHaveCount(0)
  await expect(page.getByRole('heading', { name: '图片' })).toHaveCount(0)
  await expect(body.getByTestId('task-gallery-attach')).toHaveText(/添加图片/)
  await expect(page.getByTestId('task-backlinks')).toHaveCount(0)

  const comments = page.getByTestId('task-comments')
  await expect(comments.getByTestId('task-comment-draft-rich')).toBeVisible()
  await expect(page.getByTestId('task-comments-empty')).toHaveCount(0)

  const feature = page.getByTestId('task-feature-card')
  await expect(feature.getByTestId('task-no-feature')).toHaveText('未归属 feature')
  await expect(feature.getByTestId('task-place-feature')).toHaveText('归入')
  await expect(page.getByTestId('feature-defects')).toHaveCount(0)
  const row = await feature.getByTestId('task-no-feature').boundingBox()
  const button = await feature.getByTestId('task-place-feature').boundingBox()
  expect(Math.abs((row.y + row.height / 2) - (button.y + button.height / 2))).toBeLessThan(6)
})

test('test_next_attempt_readable_summary', async ({ page, request }) => {
  const id = await newTask(request, 'f193 next')
  // Served armed without arming it for real: an autorun attempt on the suite
  // server would be released into a launch.
  await page.route(`**/api/tasks/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const res = await route.fetch()
    const json = await res.json()
    json.armed = {
      id: 9001, attempt: 1, status: 'armed', autorun: true,
      params: { skill: { name: 'goal-verified', args: '', also: [] }, model: 'opus', worktree: { branch: 'f193/s5', base: 'master' } },
    }
    json.launch_params = { params: json.armed.params, autorun: json.armed.autorun }
    await route.fulfill({ response: res, json })
  })
  await zh(page)
  await page.goto(`/tasks/${id}`)

  const card = page.getByTestId('task-next-attempt')
  await expect(card.getByTestId('task-next-skill')).toContainText('技能')
  await expect(card.getByTestId('task-next-skill')).toContainText('/goal-verified')
  await expect(card.getByTestId('task-next-autorun')).toContainText('自动运行')
  await expect(card.getByTestId('task-next-autorun').locator('dd')).toHaveText('是')
  await expect(card.getByTestId('task-next-branch')).toContainText('f193/s5 ← master')
  await expect(card.locator('.td-params')).toBeHidden()
  await card.getByTestId('task-next-raw').locator('summary').click()
  await expect(card.locator('.td-params')).toContainText('"name": "goal-verified"')
})

test('test_params_shown_after_launch_for_repeat', async ({ page, request }) => {
  const id = await newTask(request, 'd370 params')
  // Nothing armed, one settled attempt: what a repeating schedule's next fire
  // reuses (`runs.open_attempt`), so the card must still say which model.
  await page.route(`**/api/tasks/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const res = await route.fetch()
    const json = await res.json()
    json.armed = null
    json.launch_params = {
      autorun: false,
      params: { provider: 'claude', model: 'opus', effort: 'high', skill: { name: 'goal-verified', args: '', also: [] } },
    }
    await route.fulfill({ response: res, json })
  })
  await zh(page)
  await page.goto(`/tasks/${id}`)

  const card = page.getByTestId('task-next-attempt')
  await expect(card.getByRole('heading')).toHaveText('启动参数')
  await expect(card.getByTestId('task-next-note')).toHaveCount(0)
  await expect(card.getByTestId('task-next-agent').locator('dd')).toHaveText('claude · opus')
  await expect(card.getByTestId('task-next-effort').locator('dd')).toHaveText('high')
  await expect(card.locator('.td-params')).toBeHidden()
})

test('test_launch_prompt_opens_in_sheet', async ({ page, request }) => {
  const id = await newTask(request, 'f193 sheet')
  await zh(page)
  await page.goto(`/tasks/${id}`)

  await expect(page.getByTestId('task-main').locator('details[data-testid="launch-prompt"]')).toHaveCount(0)
  await expect(page.getByTestId('task-main').getByTestId('prompt-segments')).toHaveCount(0)
  const entry = page.getByTestId('task-aside').getByTestId('launch-prompt-entry')
  await expect(entry).toContainText('运行提示词')
  await expect(entry.getByTestId('launch-prompt-blocks')).toHaveText(/\d+ 段/)

  await entry.getByTestId('launch-prompt-open').click()
  const sheet = page.getByTestId('launch-prompt-sheet')
  await expect(sheet).toBeVisible()
  await expect(sheet.getByTestId('prompt-block').first()).toBeVisible()
  const shown = await sheet.getByTestId('prompt-block').count()
  await expect(entry.getByTestId('launch-prompt-blocks')).toHaveText(`· ${shown} 段`)
})

test('the arm sheet keeps its own collapsed, on-demand prompt preview', async ({ page, request }) => {
  const id = await newTask(request, 'f193 arm preview')
  await page.goto(`/tasks/${id}`)
  await expect(page.getByTestId('launch-prompt-blocks')).toBeVisible()
  let fetched = 0
  page.on('request', r => { if (r.url().endsWith(`/api/tasks/${id}/prompt-preview`)) fetched += 1 })

  await rowAction(page.getByTestId('task-detail-actions'), 'arm')
  const inline = page.getByTestId('task-arm-preview')
  await expect(inline).toBeVisible()
  await expect(inline).not.toHaveAttribute('open', /.*/)
  expect(fetched).toBe(0)
  await inline.locator('summary').click()
  await expect(inline.getByTestId('prompt-block').first()).toBeVisible()
  await expect(page.getByTestId('launch-prompt-sheet')).toHaveCount(0)
})

test('a refused resolve keeps the threads on screen', async ({ page, request }) => {
  const id = await newTask(request, 'f193 comment error')
  await api(request, 'post', `/api/tasks/${id}/comments`, { body: 'first note' })
  const { threads } = await api(request, 'get', `/api/tasks/${id}/comments`)
  const thread = threads[0].id
  await page.route(`**/api/tasks/${id}/comments/${thread}`, route => (route.request().method() === 'PATCH'
    ? route.fulfill({ status: 400, json: { error: 'nope' } }) : route.continue()))

  await page.goto(`/tasks/${id}`)
  await expect(page.getByTestId(`task-thread-${thread}`)).toContainText('first note')
  await page.getByTestId(`task-thread-resolve-${thread}`).click()
  await expect(page.getByTestId('task-comments').getByRole('alert')).toContainText('nope')
  await expect(page.getByTestId(`task-thread-${thread}`)).toContainText('first note')
})

test('test_launch_params_edit_opens_arm_sheet', async ({ page, request }) => {
  const id = await newTask(request, 'd370 edit params')
  const params = { provider: 'claude', model: 'opus', effort: 'high' }
  // A settled attempt and nothing armed: the arm sheet seeds from that
  // attempt, so editing starts from the parameters the card shows.
  await page.route(`**/api/tasks/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const res = await route.fetch()
    const json = await res.json()
    json.task.status = 'done'
    json.armed = null
    json.launch_params = { params, autorun: false }
    await route.fulfill({ response: res, json })
  })
  await page.route(`**/api/tasks/${id}/runs`, route => route.fulfill({
    json: { runs: [{ id: 9003, attempt: 1, status: 'done', autorun: false, params }] },
  }))
  await zh(page)
  await page.goto(`/tasks/${id}`)

  const edit = page.getByTestId('task-next-attempt').getByTestId('task-next-edit')
  await expect(edit).toHaveText('修改')
  await edit.click()
  await expect(page.getByTestId('task-arm-form')).toBeVisible()
  await expect(page.getByTestId('task-arm-model')).toContainText('opus')
})

test('test_launch_params_not_editable_while_running', async ({ page, request }) => {
  const id = await newTask(request, 'd370 running params')
  await page.route(`**/api/tasks/${id}`, async (route) => {
    if (route.request().method() !== 'GET') return route.continue()
    const res = await route.fetch()
    const json = await res.json()
    json.task.status = 'running'
    json.launch_params = { params: { model: 'opus' }, autorun: false }
    await route.fulfill({ response: res, json })
  })
  await zh(page)
  await page.goto(`/tasks/${id}`)

  await expect(page.getByTestId('task-next-attempt')).toBeVisible()
  await expect(page.getByTestId('task-next-edit')).toHaveCount(0)
})

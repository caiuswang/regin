import { test, expect } from './auth-fixture.js'
import { workbenchPath } from './feature-page.js'
import { verbsFor, rowAction } from './helpers/rowAction.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

const featureId = 242
function task(id, status, extra = {}) {
  return {
    id, title: `Workbench task ${id}`, body: '', status, ...verbsFor(status),
    feature_id: featureId, project_id: null, priority: 'none',
    tags: [], links: [], attachments: [], run_count: 0,
    created_at: '2026-10-01 00:00:00', ...extra,
  }
}
function ledger() {
  return {
    id: featureId, title: 'Workbench actions', origin: 'native', body: '',
    stage: { stage: 'building', rounds: 1, open_defects: 0 }, stage_live: true,
    cost: { usd: 0, sessions: 0, gaps: {} }, work_time: { active_work_ms: 0, gaps: {} },
    tokens: { input: 0, output: 0 }, sessions: { rows: [], gaps: {} },
    defects: { open: 0, total: 0, escapes: 0 }, coverage: {},
  }
}
async function stubRows(page, rows) {
  await page.route(/\/api\/features\/242$/, route => route.fulfill({ json: ledger() }))
  await page.route('**/api/tasks?**', route => route.fulfill({ json: { items: rows, next_cursor: null } }))
  await page.route('**/api/defects?feature_id=242*', route => route.fulfill({ json: { items: [], scope: 'feature' } }))
  await page.route(/\/api\/tasks\/\d+\/runs$/, route => route.fulfill({ json: { runs: [{ live: true }] } }))
}
async function viewer(page) {
  await page.addInitScript(() => {
    const user = JSON.parse(localStorage.getItem('regin_auth_user'))
    localStorage.setItem('regin_auth_user', JSON.stringify({ ...user, role: 'viewer' }))
  })
}
const row = (page, id) => page.getByTestId(`feature-task-row-${id}`)

for (const theme of ['classic', 'pixel']) {
  test.describe(`Workbench execution (${theme})`, () => {
    test.use({ pipelineTheme: theme })
    test('test_workbench_runs_and_retries_without_task_detail_navigation', async ({ page }) => {
      const errors = []
      page.on('pageerror', error => errors.push(error.message))
      const rows = [task(71, 'idea'), task(72, 'armed'), task(73, 'failed'),
        task(74, 'running', { live: { trace_id: 'workbench-live' } }),
        task(75, 'armed', { action: null, waits_on: { id: 71, title: 'Blocker' }, blocked_by: [71] })]
      await stubRows(page, rows)
      let releaseRun
      const released = new Promise(resolve => { releaseRun = resolve })
      const writes = []
      await page.route(/\/api\/tasks\/\d+\/(run|arm)$/, async route => {
        const path = new URL(route.request().url()).pathname
        writes.push(path)
        if (path.endsWith('/72/run')) {
          await released
          rows[1] = task(72, 'running', { live: { trace_id: 'started-72' }, run_count: 1 })
          await route.fulfill({ json: { ok: true, run: { attempt: 1, trace_id: 'started-72' } } })
        } else {
          rows[2] = task(73, 'done')
          await route.fulfill({ status: 409, json: { ok: false, msg: 'Task state changed; retry refused', blocking: [71] } })
        }
      })
      await page.goto(workbenchPath(featureId))
      await expect(row(page, 74).getByTestId('task-action-watch')).toHaveAttribute('href', '/trace/sessions/workbench-live')
      await expect(row(page, 75).getByTestId('task-action-run')).toHaveCount(0)
      await expect(row(page, 75).getByTestId('task-action-waits')).toHaveAttribute('href', '/tasks/71')
      await row(page, 72).getByTestId('task-action-run').click()
      await expect(row(page, 72).getByTestId('task-action-run')).toBeDisabled()
      expect(writes).toEqual(['/api/tasks/72/run'])
      releaseRun()
      await expect(row(page, 72).getByTestId('task-action-watch')).toHaveAttribute('href', '/trace/sessions/started-72')
      await row(page, 73).getByTestId('task-action-retry').click()
      await expect(row(page, 73).getByTestId('task-refusal')).toContainText('Task state changed; retry refused')
      await expect(row(page, 73).getByTestId('task-blocker-71')).toHaveAttribute('href', '/tasks#task-71')
      await expect(row(page, 73).getByTestId('task-action-retry')).toHaveCount(0)
      expect(writes).toEqual(['/api/tasks/72/run', '/api/tasks/73/run'])
      await page.setViewportSize({ width: 390, height: 844 })
      await expect(row(page, 71).getByTestId('task-action-arm')).toBeVisible()
      const overflow = await page.locator('.content-scroll').evaluate(el => el.scrollWidth - el.clientWidth)
      expect(overflow).toBeLessThanOrEqual(1)
      await row(page, 71).getByTestId('task-action-arm').click()
      await expect(page.getByTestId('task-arm')).toBeVisible()
      await expect(page).toHaveURL(new RegExp(workbenchPath(featureId) + '$'))
      expect(writes.some(path => path.endsWith('/arm'))).toBe(false)
      expect(errors).toEqual([])
    })
  })
}

test('Workbench capacity refusal keeps the accepted arm and shows current slot holders', async ({ page }) => {
  await stubRows(page, [task(72, 'armed')])
  const writes = []
  await page.route('**/api/tasks/72/run', async route => {
    writes.push(route.request().url())
    await route.fulfill({ status: 409, json: { ok: false, msg: 'Capacity full', slots: {
      used: 1, limit: 1, holders: [],
    } } })
  })
  await page.goto(workbenchPath(featureId))
  await row(page, 72).getByTestId('task-action-run').click()
  await expect(row(page, 72).getByTestId('task-refusal-slots')).toBeVisible()
  await expect(row(page, 72).getByTestId('task-action-run')).toBeEnabled()
  expect(writes).toHaveLength(1)
  await expect(page.getByTestId('task-arm')).toHaveCount(0)
})

for (const locale of ['en', 'zh-CN']) test(`Workbench viewer retains Watch and blocker links without row writes (${locale})`, async ({ page }) => {
  await viewer(page)
  await page.addInitScript(value => localStorage.setItem('regin_locale', value), locale)
  await stubRows(page, [task(71, 'idea'), task(72, 'armed'), task(73, 'failed'),
    task(74, 'running', { live: { trace_id: 'workbench-live' } }),
    task(75, 'armed', { action: null, waits_on: { id: 71 }, blocked_by: [71] })])
  await page.goto(workbenchPath(featureId))
  await expect(row(page, 74).getByTestId('task-action-watch')).toHaveAttribute('href', '/trace/sessions/workbench-live')
  await expect(row(page, 75).getByTestId('task-action-waits')).toHaveAttribute('href', '/tasks/71')
  for (const verb of ['arm', 'run', 'retry', 'stop']) await expect(page.getByTestId(`task-action-${verb}`)).toHaveCount(0)
  await expect(page.getByTestId('task-menu')).toHaveCount(0)
  await expect(page.getByTestId('feature-task-menu-71')).toHaveCount(0)
})

async function seedGraph(page) {
  const login = await page.request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })
  const { token } = await login.json()
  const headers = { Authorization: `Bearer ${token}` }
  const create = async (path, data) => {
    const response = await page.request.post(`${API_BASE}/api/${path}`, { headers, data })
    expect(response.ok()).toBeTruthy()
    return response.json()
  }
  const feature = (await create('features', { title: `Workbench graph ${test.info().testId}` })).id
  const a = (await create('tasks', { title: 'Workbench graph A', feature_id: feature })).task.id
  const b = (await create('tasks', { title: 'Workbench graph B', feature_id: feature })).task.id
  return { feature, a, b, headers }
}
async function openGraph(page, feature, a) {
  await page.goto(workbenchPath(feature, 'feature-graph'))
  await expect(page.getByTestId(`graph-node-${a}`)).toBeVisible()
}

test('test_feature_graph_reuses_task_actions_and_dependency_editing', async ({ page }) => {
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  const { feature, a, b } = await seedGraph(page)
  let listReads = 0
  page.on('request', request => {
    const url = new URL(request.url())
    if (url.pathname === '/api/tasks' && url.searchParams.get('feature_id') === String(feature)) listReads++
  })
  await openGraph(page, feature, a)
  const node = page.getByTestId(`graph-node-${a}`)
  await expect(page.getByTestId('feature-graph-open')).toHaveAttribute('href', `/tasks?feature_id=${feature}&view=graph&open=0`)
  await node.getByTestId('task-action-arm').click()
  await expect(page.getByTestId('task-arm')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('task-arm')).toHaveCount(0)
  const beforeAdd = listReads
  await node.hover()
  await page.getByTestId(`graph-connect-left-${a}`).focus()
  await page.keyboard.press('Enter')
  await page.getByTestId('task-edge-picker-filter').fill('Workbench graph B')
  await page.getByTestId(`task-edge-picker-check-${b}`).click()
  await page.getByTestId('task-edge-picker-save').click()
  await expect(page.getByTestId(`graph-edge-${a}-${b}`)).toHaveCount(1)
  await expect.poll(() => listReads).toBeGreaterThan(beforeAdd)
  const beforeRemove = listReads
  await page.getByTestId(`graph-edge-hit-${a}-${b}`).dispatchEvent('mouseenter')
  await page.getByTestId(`graph-edge-remove-${a}-${b}`).click()
  await expect(page.getByTestId(`graph-edge-${a}-${b}`)).toHaveCount(0)
  await expect.poll(() => listReads).toBeGreaterThan(beforeRemove)

  await page.getByRole('button', { name: 'Zoom in', exact: true }).click()
  await page.getByRole('button', { name: 'Fit to width', exact: true }).click()
  await rowAction(row(page, b), 'mark_done')
  await page.getByRole('button', { name: 'Mark done', exact: true }).last().click()
  await expect(page.getByTestId(`graph-node-${b}`)).toHaveAttribute('data-pl-tag', 'done')
  await expect(page.getByTestId('wb-nav-tasks')).toContainText('1/2')
  await expect(page).toHaveURL(new RegExp(`/features/${feature}/workbench`))
  expect(errors).toEqual([])
})

test('Feature graph refusal preserves accepted edges and viewer sees only navigation', async ({ page }) => {
  const { feature, a, b, headers } = await seedGraph(page)
  const response = await page.request.put(`${API_BASE}/api/tasks/${a}/deps`, { headers, data: { depends_on: [b] } })
  expect(response.ok()).toBeTruthy()
  await openGraph(page, feature, a)
  await page.getByTestId(`graph-node-${b}`).hover()
  const handle = await page.getByTestId(`graph-connect-left-${b}`).boundingBox()
  const target = await page.getByTestId(`graph-node-${a}`).boundingBox()
  await page.mouse.move(handle.x + handle.width / 2, handle.y + handle.height / 2)
  await page.mouse.down()
  await page.mouse.move(target.x + target.width / 2, target.y + target.height / 2, { steps: 8 })
  await page.mouse.up()
  await expect(page.getByTestId('graph-refusal')).toBeVisible()
  await expect(page.getByTestId(`graph-edge-${a}-${b}`)).toHaveCount(1)
  await expect(page.getByTestId(`graph-edge-${b}-${a}`)).toHaveCount(0)
  await page.route(`**/api/tasks/${a}/deps`, route => route.fulfill({
    status: 409, json: { ok: false, msg: 'Dependency edit refused', pair: [a, b] },
  }))
  await page.getByTestId(`graph-edge-hit-${a}-${b}`).dispatchEvent('mouseenter')
  await page.getByTestId(`graph-edge-remove-${a}-${b}`).click()
  await expect(page.getByTestId('graph-refusal')).toContainText('Dependency edit refused')
  await expect(page.getByTestId(`graph-edge-${a}-${b}`)).toHaveCount(1)
  await viewer(page)
  await page.reload()
  await expect(page.getByTestId(`graph-node-${a}`)).toBeVisible()
  await expect(page.getByTestId(`graph-connect-left-${a}`)).toHaveCount(0)
  await expect(page.getByTestId(`graph-edge-hit-${a}-${b}`)).toHaveCount(0)
  await expect(page.getByTestId('task-action-arm')).toHaveCount(0)
  await expect(page.getByTestId(`graph-node-${a}`).getByRole('link')).toHaveAttribute('href', `/tasks/${a}`)
})

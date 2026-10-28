/**
 * F185 S2 — the workbench task section's ⋯ menu and its selection bar.
 *
 * Stubbed: every assertion is about which verbs a row draws and what the page
 * sends. The task list is served from a mutable array, so a PATCH that moves a
 * task away is what the re-read then omits.
 */
import { test, expect } from './auth-fixture.js'
import { overviewPath, workbenchPath } from './feature-page.js'
import { verbsFor } from './helpers/rowAction.js'

function ledger() {
  return {
    id: 242, title: 'Feature workbench', origin: 'native',
    external_ref: null, external_url: null, sync_error: null,
    body: '## Intent\n\nRow verbs.', project_id: null, project_name: null, branch: null,
    stage: { stage: 'building', blurb: 'being built', rounds: 1, claimed_at: null, open_defects: 0, escapes: 0 },
    synced_at: null, stage_live: true,
    cost: { usd: 1, upper_bound: false, sessions: 0, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 0, gaps: {} },
    human_prompts: { prompts: 0, sessions: 0, run_sessions: 0, gaps: {} },
    tokens: { input: 0, output: 0 },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0, gaps: {} },
    coverage: { declared_sessions: 0, all_sessions: 0, declared_usd: 0, all_usd: 0 },
    images: [], links: { follows: [], followed_by: [], related: [] }, referenced_by: [],
    next_step: null, verbs: ['ship', 'abandon'],
    ship_check: { warnings: [], open_tasks: [], open_defects: [] },
    slice_tasks: 0,
  }
}

function task(id, status, over = {}) {
  return {
    id, title: `task ${id} (${status})`, body: '', status, kind: 'task',
    source: 'web', tags: [], links: [], priority: 'none', priority_rank: 4,
    project_id: null, feature_id: 242, assignee: null, assignee_name: null, external_id: null,
    created_by: 1, created_at: '2026-10-01 10:00:00', updated_at: '2026-10-01 10:00:00',
    images: [], run_count: 0, blocked_by: [], waits_on: null, live: null,
    ...verbsFor(status), ...over,
  }
}

const RUNNING = () => task(81, 'running', { live: { run_id: 9, trace_id: 'tr81abcdef', attempt: 1, started_at: null } })
const ARMED = () => task(82, 'armed')
const DONE = () => task(83, 'done')
const IDEA = () => task(84, 'idea')
const OTHER = { id: 300, title: 'Another feature', origin: 'native', stage: { stage: 'building' } }

/** `refuse`: task ids whose PATCH answers 400 with a reason. */
async function stub(page, { tasks, refuse = [] }) {
  const writes = []
  const rows = tasks
  await page.route(/\/api\/features\/\d+(\/[\w/]+)?(\?.*)?$/, async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname.replace(/^\/api\/features\/\d+/, '')
    if (req.method() !== 'GET') return route.fallback()
    if (path === '') return route.fulfill({ json: ledger() })
    if (path === '/slices') return route.fulfill({ json: { rows: [], sliceable: false, tail_missing: false, problems: [], refusal: null, scenarios: { covered: 0, total: 0 } } })
    if (path === '/branches') return route.fulfill({ json: { integration: { name: null, exists: false }, runs: [] } })
    return route.fallback()
  })
  await page.route(/\/api\/features\?/, (route) =>
    route.fulfill({ json: { items: [ledger(), OTHER], total: 2, next_cursor: null } }))
  await page.route('**/api/tasks?**', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { items: rows.filter(t => t.feature_id === 242), next_cursor: null } })
    : route.fallback())
  await page.route(/\/api\/tasks\/\d+$/, async (route) => {
    const req = route.request()
    if (req.method() !== 'PATCH') return route.fallback()
    const id = Number(new URL(req.url()).pathname.split('/').pop())
    const body = req.postDataJSON()
    writes.push({ id, body })
    if (refuse.includes(id)) {
      return route.fulfill({ status: 400, json: { error: `task #${id} is locked by its run`, field: 'feature_id' } })
    }
    const row = rows.find(t => t.id === id)
    row.feature_id = body.feature_id
    return route.fulfill({ json: { task: row, armed: null, feature: null } })
  })
  await page.route('**/api/defects?feature_id=*', (route) =>
    route.fulfill({ json: { items: [], scope: 'feature' } }))
  return writes
}

const confirmBox = (page) => page.locator('div.fixed.inset-0.z-50')
const acceptConfirm = (page) => confirmBox(page).getByRole('button').last().click()
const cancelConfirm = (page) => confirmBox(page).getByRole('button').first().click()

async function menuOf(page, id) {
  await page.getByTestId(`feature-task-menu-${id}`).click()
  const menu = page.getByRole('menu')
  await expect(menu).toBeVisible()
  const ids = await menu.getByRole('menuitem').evaluateAll(els => els.map(e => e.dataset.testid))
  await page.keyboard.press('Escape')
  await expect(menu).toHaveCount(0)
  return ids
}

async function pickFeature(page, id) {
  await expect(page.getByTestId('feature-task-move')).toBeVisible()
  await page.getByTestId('feature-task-move-picker').click()
  await page.getByTestId(`feature-task-move-picker-option-${id}`).click()
}

test('test_task_row_menu_follow_state', async ({ page }) => {
  await stub(page, { tasks: [RUNNING(), ARMED(), DONE(), IDEA()] })
  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('feature-task-row-84')).toBeVisible()

  const always = ['ft-verb-open', 'ft-verb-deps', 'ft-verb-move', 'ft-verb-detach']
  expect((await menuOf(page, 81)).sort()).toEqual([...always, 'ft-verb-live'].sort())
  expect((await menuOf(page, 82)).sort()).toEqual([...always, 'ft-verb-arm'].sort())
  expect((await menuOf(page, 83)).sort()).toEqual([...always].sort())
  expect((await menuOf(page, 84)).sort()).toEqual([...always, 'ft-verb-arm'].sort())

  // A running row whose session has not announced itself has nothing to open.
  await page.unroute('**/api/tasks?**')
  await page.route('**/api/tasks?**', (route) => route.fulfill({
    json: { items: [task(81, 'running')], next_cursor: null } }))
  await page.reload()
  await expect(page.getByTestId('feature-task-row-81')).toBeVisible()
  expect(await menuOf(page, 81)).not.toContain('ft-verb-live')

  // The navigations land where they say.
  await page.unroute('**/api/tasks?**')
  await page.route('**/api/tasks?**', (route) => route.fulfill({
    json: { items: [RUNNING()], next_cursor: null } }))
  await page.reload()
  await page.getByTestId('feature-task-menu-81').click()
  await page.getByTestId('ft-verb-live').click()
  await expect(page).toHaveURL(/\/trace\/sessions\/tr81abcdef$/)
})

test('test_bulk_task_actions', async ({ page }) => {
  const rows = [ARMED(), DONE(), IDEA()]
  const writes = await stub(page, { tasks: rows })
  const arms = []
  const historyReads = []
  await page.route('**/api/agent-runs/launch-options', route => route.fulfill({ json: {
    enabled: true, cwds: ['/tmp/f185-repo'], workspaces: [], models: [], permission_modes: ['default'],
    efforts: [], default_permission_mode: 'default', detached_detail: '', providers: [],
  } }))
  await page.route('**/api/agent-runs/skill-options*', route => route.fulfill({ json: { skills: [] } }))
  await page.route(/\/api\/tasks\/\d+\/arm-proposal$/, route => route.fulfill({ status: 404, json: { error: 'not a slice' } }))
  await page.route(/\/api\/tasks\/\d+\/prompt-preview$/, route => route.fulfill({ json: { prompt: '' } }))
  await page.route(/\/api\/tasks\/\d+\/runs$/, (route) => {
    historyReads.push(Number(new URL(route.request().url()).pathname.split('/')[3]))
    return route.fulfill({ json: { runs: [] } })
  })
  await page.route(/\/api\/tasks\/\d+\/arm$/, (route) => {
    const id = Number(new URL(route.request().url()).pathname.split('/')[3])
    arms.push(id)
    const row = rows.find(t => t.id === id)
    return route.fulfill({ json: { task: { ...row, status: 'armed' }, armed: null, feature: null } })
  })
  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('wb-summary-tasks')).toHaveText('1 of 3 done')

  await page.getByTestId('feature-task-pick-82').click()
  await page.getByTestId('feature-task-pick-84').click()
  await expect(page.getByTestId('feature-task-bulk')).toContainText('2 selected')
  // Both offer arm; a done row added to the selection does not raise the count.
  await page.getByTestId('feature-task-pick-83').click()
  await expect(page.getByTestId('feature-task-bulk-arm')).toContainText('2')
  await page.getByTestId('feature-task-pick-83').click()

  // Cancelling the launch's confirm opens nothing.
  await page.getByTestId('feature-task-bulk-arm').click()
  await cancelConfirm(page)
  await expect(page.getByTestId('task-arm')).toHaveCount(0)

  // Bulk launch confirms, then opens the task page's own arm sheet for each
  // in turn — a fresh sheet per task, which reads that task's own history.
  await page.getByTestId('feature-task-bulk-arm').click()
  await acceptConfirm(page)
  await expect(page.getByTestId('task-arm')).toContainText('task 82 (armed)')
  await expect(page.getByTestId('task-arm-form')).toBeVisible()
  await page.getByTestId('task-arm-submit').click()
  await expect(page.getByTestId('task-arm')).toContainText('task 84 (idea)')
  await expect(page.getByTestId('task-arm-form')).toBeVisible()
  expect(arms).toEqual([82])
  expect(historyReads).toEqual(expect.arrayContaining([82, 84]))
  // Closing a sheet ends the queue; the armed row left the selection, the
  // skipped one is still in it.
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('task-arm')).toHaveCount(0)
  await expect(page.getByTestId('feature-task-bulk')).toContainText('1 selected')
  expect(writes).toEqual([])

  // Cancelling the move's confirm sends nothing.
  await page.getByTestId('feature-task-pick-82').click()
  await page.getByTestId('feature-task-bulk-move').click()
  await pickFeature(page, 300)
  await cancelConfirm(page)
  expect(writes).toEqual([])

  await page.getByTestId('feature-task-bulk-move').click()
  await pickFeature(page, 300)
  await expect(confirmBox(page)).toContainText('2 tasks move to feature #300')
  await acceptConfirm(page)
  await expect(page.getByTestId('feature-task-row-82')).toHaveCount(0)
  await expect(page.getByTestId('feature-task-row-84')).toHaveCount(0)
  expect(writes).toEqual([
    { id: 82, body: { feature_id: 300 } },
    { id: 84, body: { feature_id: 300 } },
  ])
  await expect(page.getByTestId('wb-summary-tasks')).toHaveText('1 of 1 done')
  await expect(page.getByTestId('feature-task-bulk')).toHaveCount(0)

  await page.goto(overviewPath(242))
  await expect(page.getByTestId('fact-tasks')).toHaveText('1 of 1 tasks done')
})

test('row failure stays on the row, and detach confirms first', async ({ page }) => {
  const writes = await stub(page, { tasks: [ARMED(), IDEA()], refuse: [82] })
  await page.goto(workbenchPath(242))

  await page.getByTestId('feature-task-menu-84').click()
  await page.getByTestId('ft-verb-detach').click()
  await cancelConfirm(page)
  expect(writes).toEqual([])

  await page.getByTestId('feature-task-menu-82').click()
  await page.getByTestId('ft-verb-detach').click()
  await acceptConfirm(page)
  await expect(page.getByTestId('feature-task-refusal-82')).toContainText('locked by its run')
  await expect(page.getByTestId('feature-task-row-82')).toBeVisible()
  await expect(page.getByTestId('flash')).toHaveCount(0)
  expect(writes).toEqual([{ id: 82, body: { feature_id: null } }])

  // The same feature is not a move.
  await page.getByTestId('feature-task-menu-84').click()
  await page.getByTestId('ft-verb-move').click()
  await pickFeature(page, 242)
  await expect(page.getByTestId('feature-task-move-same')).toBeVisible()
  expect(writes).toHaveLength(1)
})

test('viewer sees no pick boxes and no ⋯ menu on task rows', async ({ page }) => {
  await page.addInitScript(() => {
    const raw = localStorage.getItem('regin_auth_user')
    if (raw) localStorage.setItem('regin_auth_user', JSON.stringify({ ...JSON.parse(raw), role: 'viewer' }))
  })
  await stub(page, { tasks: [RUNNING(), IDEA()] })
  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('feature-task-row-84')).toBeVisible()
  await expect(page.locator('[data-testid^="feature-task-menu-"]')).toHaveCount(0)
  await expect(page.locator('[data-testid^="feature-task-pick-"]')).toHaveCount(0)
})

test('test_row_verbs_mobile', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await stub(page, { tasks: [RUNNING(), ARMED(), DONE(), IDEA()] })
  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('feature-task-row-84')).toBeVisible()
  await page.getByTestId('feature-task-pick-82').click()
  await page.getByTestId('feature-task-pick-84').click()
  const bar = page.getByTestId('feature-task-bulk')
  await expect(bar).toBeVisible()

  const box = await bar.boundingBox()
  for (const id of ['feature-task-bulk-arm', 'feature-task-bulk-move', 'feature-task-bulk-clear']) {
    const b = await page.getByTestId(id).boundingBox()
    expect(b.x).toBeGreaterThanOrEqual(box.x)
    expect(b.x + b.width).toBeLessThanOrEqual(box.x + box.width + 0.5)
  }
  for (const id of [81, 82, 83, 84]) {
    const row = await page.getByTestId(`feature-task-row-${id}`).boundingBox()
    const menu = await page.getByTestId(`feature-task-menu-${id}`).boundingBox()
    expect(menu.x + menu.width).toBeLessThanOrEqual(row.x + row.width + 0.5)
    expect(menu.height).toBeGreaterThanOrEqual(44)
  }
  const overflow = await page.evaluate(() => {
    const el = document.querySelector('.content-scroll') || document.documentElement
    return { doc: document.documentElement.scrollWidth - document.documentElement.clientWidth,
             pane: el.scrollWidth - el.clientWidth }
  })
  expect(overflow.doc).toBeLessThanOrEqual(0)
  expect(overflow.pane).toBeLessThanOrEqual(0)
})

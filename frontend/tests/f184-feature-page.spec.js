/**
 * F184 S2 — the feature page as an overview plus a workbench.
 *
 * The acceptance scenarios of the feature's spec, one test each. Stubbed:
 * every assertion is about what the two readings render and what they send.
 */
import { test, expect } from './auth-fixture.js'
import { openMoreMenu, openSection, workbenchPath } from './feature-page.js'

const LONG = Array.from({ length: 40 }, (_, i) => `Paragraph ${i} explains one more part of the design in plain words.`).join('\n\n')
const SPEC = [
  '## Intent', '', 'Split the page into an overview and a workbench. It reads better.', '',
  '## Acceptance', '', '```gherkin',
  'Scenario: test_one the first thing holds', 'Scenario: test_two the second thing holds', '```', '',
  '## Notes', '', LONG,
].join('\n')

function ledger(over = {}) {
  return {
    id: 242, title: 'Feature workbench', origin: 'native',
    external_ref: null, external_url: null, sync_error: null,
    body: SPEC, project_id: null, project_name: null, branch: null,
    stage: { stage: 'building', blurb: 'being built', rounds: 1, claimed_at: null, open_defects: 1, escapes: 0 },
    synced_at: null, stage_live: true,
    cost: { usd: 41.9, upper_bound: true, sessions: 1, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 5_400_000, gaps: {} },
    tokens: { input: 1200, output: 3400 },
    sessions: {
      rows: [{
        trace_id: 'abcdef0123456789', short_trace: 'abcdef01', date: '2026-10-01', title: 'a session',
        command: null, display_title: null, is_primary: true, task_id: null, provenance: 'declared',
        round: 1, cost_usd: 1.5,
      }],
      gaps: { traceless_runs: 0 },
    },
    defects: { open: 1, total: 1, escapes: 0, gaps: {} },
    coverage: { declared_sessions: 1, all_sessions: 10, declared_usd: 1.5, all_usd: 20 },
    attachments: [], links: { follows: [], followed_by: [], related: [] }, referenced_by: [],
    next_step: { kind: 'resolve_defects', label: 'Resolve 1 open defect', target: '/features/242#feature-defects' },
    verbs: ['ship', 'abandon'],
    ship_check: { warnings: [], open_tasks: [], open_defects: [{ id: 149, symptom: 'the spec is write-only' }] },
    slice_tasks: 0,
    ...over,
  }
}

const TASKS = [{
  id: 71, title: 'wire the spec block', body: '', status: 'done', kind: 'task',
  source: 'web', tags: [], links: [], priority: 'none', priority_rank: 4,
  project_id: null, feature_id: 242, assignee: null, assignee_name: null, external_id: null,
  created_by: 1, created_at: '2026-09-14 10:00:00', updated_at: '2026-09-14 10:00:00',
  attachments: [], run_count: 1,
}]
const DEFECTS = [{
  id: 149, feature_id: 242, feature_title: 'Feature workbench', symptom: 'the spec is write-only',
  status: 'open', round: 1, blamed_event_kind: null, missing_check: null, suspect_paths: [],
  fix_task_id: null, opened_at: '2026-09-14 12:00:00', closed_at: null,
}]
const SLICES = {
  rows: [{ n: 'S1', title: 'first slice', depends_on: [], base: 'master', skill: 'goal-verified', task_id: null, task_status: null }],
  sliceable: true, problems: [], refusal: null, scenarios: { covered: 1, total: 2 },
}

/** Every read the two readings fire; `posts` collects the writes. */
async function stub(page, { body = ledger(), tasks = TASKS, defects = DEFECTS, slices = SLICES } = {}) {
  const posts = []
  await page.route(/\/api\/features\/\d+(\/[\w/]+)?(\?.*)?$/, async (route) => {
    const req = route.request()
    const path = new URL(req.url()).pathname.replace(/^\/api\/features\/\d+/, '')
    if (req.method() === 'GET') {
      if (path === '') return route.fulfill({ json: body })
      if (path === '/slices') return route.fulfill({ json: slices })
      if (path === '/branches') return route.fulfill({ json: { integration: { name: null, exists: false }, runs: [] } })
      return route.fallback()
    }
    posts.push(`${req.method()} ${path}`)
    if (path === '/ship' || path === '/abandon') return route.fulfill({ json: body })
    if (path === '/transcribe') return route.fulfill({ json: { refused: [] } })
    if (path.startsWith('/attribute/')) return route.fulfill({ json: { ok: true } })
    return route.fallback()
  })
  await page.route('**/api/tasks?**', (route) => route.request().method() === 'GET'
    ? route.fulfill({ json: { items: tasks, next_cursor: null } }) : route.fallback())
  await page.route('**/api/defects?feature_id=*', (route) =>
    route.fulfill({ json: { items: defects, scope: 'feature' } }))
  return posts
}

async function asViewer(page) {
  await page.addInitScript(() => {
    const raw = localStorage.getItem('regin_auth_user')
    if (raw) {
      const user = JSON.parse(raw)
      user.role = 'viewer'
      localStorage.setItem('regin_auth_user', JSON.stringify(user))
    }
  })
}

// `ConfirmDialog` carries no role; its overlay is the one fixed z-50 layer.
const confirmBox = (page) => page.locator('div.fixed.inset-0.z-50')
const acceptConfirm = (page) => confirmBox(page).getByRole('button').last().click()

test('test_editor_reaches_every_write_action', async ({ page }) => {
  const posts = await stub(page)

  // Overview: rename, and the `c` shortcut for report-defect.
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-overview')).toBeVisible()
  await page.getByTestId('feature-title').click()
  await expect(page.getByTestId('feature-title-input')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.locator('body').click({ position: { x: 5, y: 5 } })
  await page.keyboard.press('c')
  await expect(page.getByTestId('new-defect-feature-chosen')).toContainText('#242')
  await page.keyboard.press('Escape')
  // Edit spec in place on the overview.
  await page.getByTestId('feature-spec-edit').click()
  await expect(page.getByTestId('feature-spec-save')).toBeVisible()
  await page.getByTestId('feature-spec-cancel').click()

  // Workbench: project, ship, abandon, related, transcribe, images, new task,
  // stage step, report defect, batch fix, declare, undeclare.
  await page.getByTestId('feature-view-workbench').click()
  await expect(page.getByTestId('feature-project-select')).toBeVisible()

  await page.getByTestId('ship-feature').click()
  await expect(confirmBox(page)).toContainText('#149')
  await acceptConfirm(page)
  await expect.poll(() => posts).toContain('POST /ship')

  await openMoreMenu(page)
  await page.getByTestId('abandon-feature').click()
  await acceptConfirm(page)
  await expect.poll(() => posts).toContain('POST /abandon')

  await openSection(page, 'related')
  await expect(page.getByTestId('related-add')).toBeVisible()

  await openSection(page, 'slices')
  await page.getByTestId('slices-transcribe').click()
  await expect.poll(() => posts).toContain('POST /transcribe')

  await openSection(page, 'images')
  await expect(page.getByTestId('task-image-attach')).toBeVisible()

  await page.getByTestId('feature-new-task').click()
  await expect(page.getByTestId('task-composer-stage')).toBeVisible()
  await page.keyboard.press('Escape')

  await page.getByTestId('feature-verb-spec').click()
  await expect(page.getByTestId('feature-step-dialog')).toBeVisible()
  await page.keyboard.press('Escape')

  await page.getByTestId('feature-report-defect').click()
  await expect(page.getByTestId('new-defect-feature-chosen')).toContainText('#242')
  await page.keyboard.press('Escape')

  await page.getByTestId('defect-select-149').click()
  await expect(page.getByTestId('feature-defects-batch-create')).toBeVisible()

  await openSection(page, 'sessions')
  await page.getByTestId('feature-declare-session').click()
  await expect(page.getByRole('dialog')).toBeVisible()
  await page.keyboard.press('Escape')

  await page.locator('#feature-sessions .ev-row').first().hover()
  await page.locator('.ev-undeclare').first().click()
  await acceptConfirm(page)
  await expect.poll(() => posts.some(p => p.startsWith('DELETE /attribute/'))).toBe(true)
})

// The folded body's mask makes it a stacking context; a first heading that
// reaches the floated Edit must not take its click. Pinned flush so the
// overlap does not hinge on the runner's font metrics.
test('test_spec_edit_stays_clickable_over_a_flush_first_heading', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await page.addStyleTag({ content: '.fs-body > h2:first-of-type { margin-top: 0 !important; }' })
  const edit = page.getByTestId('feature-spec-edit')
  const [eb, hb] = [await edit.boundingBox(), await page.locator('.fs-body > h2').first().boundingBox()]
  expect(hb.y).toBeLessThan(eb.y + eb.height)
  await edit.click({ timeout: 3000 })
  await expect(page.getByTestId('feature-spec-save')).toBeVisible()
})

test('test_viewer_sees_no_write_controls', async ({ page }) => {
  await asViewer(page)
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-overview')).toBeVisible()
  for (const id of ['feature-spec-edit', 'overview-ship', 'feature-new-defect', 'overview-new-follow-up']) {
    await expect(page.getByTestId(id)).toHaveCount(0)
  }

  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('feature-workbench')).toBeVisible()
  for (const key of ['spec', 'slices', 'images', 'sessions', 'related']) await openSection(page, key)
  await expect(page.getByTestId('slices-rows')).toBeVisible()
  for (const id of [
    'ship-feature', 'reopen-feature', 'feature-more', 'feature-new-defect', // B9, A3
    'feature-spec-edit', 'related-add',                                      // F3, G2
    'slices-transcribe', 'slices-arm-all',                                   // H2
    'feature-new-task', 'feature-verb-spec', 'task-image-attach',            // J3, I2
    'feature-report-defect', 'defect-select-149', 'feature-defects-batch',   // K1, K2
    'feature-declare-session', 'feature-project-select',                     // L1, B7
  ]) {
    await expect(page.getByTestId(id), id).toHaveCount(0)
  }
  await expect(page.locator('.ev-undeclare')).toHaveCount(0)
})

test('test_tracked_feature_keeps_remote_branch', async ({ page }) => {
  const tracked = ledger({
    origin: 'github', stage_live: false, external_ref: 'GH-12',
    external_url: 'https://github.com/o/r/issues/12', synced_at: '2026-10-28 10:00:00',
  })
  await stub(page, { body: tracked })
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-spec-tracker-link')).toContainText('Edit in Github')
  await expect(page.getByTestId('feature-spec-edit')).toHaveCount(0)
  await page.getByTestId('feature-title').click()
  await expect(page.getByTestId('feature-title-input')).toHaveCount(0)

  await page.getByTestId('feature-view-workbench').click()
  await expect(page.getByTestId('wb-summary-spec')).toContainText('from GH-12')
  await openMoreMenu(page)
  await expect(page.getByTestId('refresh-stage')).toContainText('GH-12')

  // A native feature has no refresh at all.
  await page.keyboard.press('Escape')
})

test('test_tracked_feature_keeps_remote_branch — native has no refresh', async ({ page }) => {
  await stub(page, { body: ledger({ verbs: [] }) })
  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('workbench-head')).toBeVisible()
  await expect(page.getByTestId('feature-more')).toHaveCount(0)
  await expect(page.getByTestId('stage-live')).toBeVisible()
})

for (const width of [1440, 390]) {
  test(`test_hash_deep_link_lands_on_section @${width}`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 })
    await stub(page)
    await page.goto('/features/242#feature-sessions')
    await expect(page).toHaveURL(/\/features\/242\/workbench#feature-sessions$/)
    await expect(page.getByTestId('wb-toggle-sessions')).toHaveAttribute('aria-expanded', 'true')
    const rows = page.locator('#feature-sessions .ev-row')
    await expect(rows.first()).toBeInViewport()
    // Not under a sticky strip: the section's heading clears every stuck element.
    await expect.poll(() => page.evaluate(() => {
      const head = document.querySelector('#wb-section-sessions').getBoundingClientRect().top
      const stuck = [...document.querySelectorAll('[data-testid="workbench-nav"], .pipeline-head, header')]
        .filter(el => getComputedStyle(el).position === 'sticky')
        .map(el => el.getBoundingClientRect().bottom)
      return stuck.every(bottom => head >= bottom - 1)
    })).toBe(true)
  })
}

test('test_hash_deep_link_lands_on_section — every ledger anchor', async ({ page }) => {
  await stub(page)
  const landing = {
    'feature-spec': 'spec', slices: 'slices', 'feature-images': 'images', 'feature-tasks': 'tasks',
    'feature-graph': 'tasks', 'feature-defects': 'defects', 'feature-related': 'related',
  }
  for (const [anchor, key] of Object.entries(landing)) {
    await page.goto(workbenchPath(242, anchor))
    await expect(page.getByTestId(`wb-toggle-${key}`)).toHaveAttribute('aria-expanded', 'true')
    await expect(page.getByTestId(`wb-section-${key}`)).toBeInViewport()
  }
})

test('test_empty_feature_shows_empty_states', async ({ page }) => {
  const empty = ledger({
    body: null, stage: { stage: 'specced', blurb: 'declared', rounds: 0, claimed_at: null, open_defects: 0, escapes: 0 },
    cost: { usd: null, sessions: 0, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 0, gaps: {} },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0, gaps: {} },
    next_step: { kind: 'none' }, ship_check: null,
  })
  await stub(page, { body: empty, tasks: [], defects: [], slices: { ...SLICES, rows: [], sliceable: false, scenarios: { covered: 0, total: 0 } } })
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-spec-empty')).toBeVisible()
  await expect(page.getByTestId('overview-tasks-empty')).toBeVisible()
  await expect(page.getByTestId('overview-tasks-empty').getByRole('link'))
    .toHaveAttribute('href', '/features/242/workbench#feature-tasks')
  await expect(page.getByTestId('fact-tasks')).toContainText('No tasks yet')
  await expect(page.getByTestId('fact-defects')).toContainText('No open defects')

  await page.goto(workbenchPath(242))
  await expect(page.getByTestId('tasks-show-graph')).toHaveCount(0)
  await expect(page.locator('#feature-graph')).toHaveCount(0)
  for (const key of ['spec', 'slices', 'images', 'tasks', 'defects', 'sessions', 'related']) {
    await expect(page.getByTestId(`wb-summary-${key}`), key).not.toBeEmpty()
  }
  for (const key of ['spec', 'slices', 'images', 'sessions', 'related']) await openSection(page, key)
  for (const id of ['feature-spec-empty', 'slices-empty', 'feature-images-empty', 'feature-tasks-empty',
    'feature-defects-empty', 'none-declared']) {
    await expect(page.getByTestId(id), id).toBeVisible()
  }
  await expect(page.getByTestId('feature-related')).not.toBeEmpty()
})

test('test_ledger_gates_pass — no horizontal overflow on either reading', async ({ page }) => {
  await stub(page)
  for (const width of [1440, 390]) {
    await page.setViewportSize({ width, height: 900 })
    for (const path of ['/features/242', workbenchPath(242)]) {
      await page.goto(path)
      await expect(page.getByTestId('feature-title')).toBeVisible()
      const over = await page.evaluate(() => {
        const pane = document.querySelector('.content-scroll')
        return pane ? pane.scrollWidth - pane.clientWidth : 0
      })
      expect(over, `${path} @${width}`).toBeLessThanOrEqual(1)
    }
  }
})

test('test_ledger_gates_pass — a phone keeps every row readable inside the pane', async ({ page }) => {
  const row = ledger().sessions.rows[0]
  const sessions = {
    rows: [{
      ...row, title: '/goal-verified-treenav', display_title: 'S1 — round one: collect the design and diff it',
      command: '/goal-verified-treenav', task_id: 688, provenance: 'run', cost_usd: 22.05,
    }],
    gaps: { traceless_runs: 0 },
  }
  const defects = [{ ...DEFECTS[0], symptom: 'the workbench overflows sideways at 390 when a chip row is long' }]
  await stub(page, { body: ledger({ sessions }), defects })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(workbenchPath(242, 'feature-sessions'))
  await openSection(page, 'defects')
  await expect(page.locator('#feature-sessions .ev-row')).toHaveCount(1)
  const m = await page.evaluate(() => {
    const pane = document.querySelector('.content-scroll')
    const right = pane.getBoundingClientRect().right
    const box = (sel) => document.querySelector(sel).getBoundingClientRect()
    return {
      over: pane.scrollWidth - pane.clientWidth,
      line: box('[data-testid="defect-line-149"]').width,
      title: box('#feature-sessions .ev-title').width,
      outside: ['.ev-title', '.ev-cost', '.ev-cmd', '.ledger-tag']
        .filter(sel => box(`#feature-sessions ${sel}`).right > right),
    }
  })
  expect(m.over).toBeLessThanOrEqual(1)
  expect(m.line).toBeGreaterThan(80)
  expect(m.title).toBeGreaterThan(80)
  expect(m.outside).toEqual([])
})

test('test_overview_spec_carries_no_card_title', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-spec-edit')).toBeVisible()
  await expect(page.getByTestId('feature-spec').locator('.card-header')).toHaveCount(0)
})

test('test_overview_reads_the_spec', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('overview-summary')).toHaveText('Split the page into an overview and a workbench.')
  await expect(page.getByTestId('feature-spec-more')).toBeVisible()
  await page.getByTestId('feature-spec-more').click()
  await expect(page.getByTestId('feature-spec-more')).toHaveCount(0)
  // Open defect → no direct ship; the facts count off `defects`.
  await expect(page.getByTestId('overview-ship')).toHaveCount(0)
  await expect(page.getByTestId('fact-defects')).toContainText('1 open defect blocks ship')
  await expect(page.getByTestId('fact-tasks')).toContainText('1 of 1 tasks done')
})

// ── F192 S2: the overview lists tasks, not acceptance or cost ───────────────

const task = (id, over = {}) => ({ ...TASKS[0], id, title: `task ${id}`, status: 'idea', ...over })

test('test_overview_has_no_acceptance_or_status', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-spec-body')).toContainText('test_one the first thing holds')
  await expect(page.getByTestId('overview-acceptance')).toHaveCount(0)
  await expect(page.locator('#overview-acceptance, #overview-status')).toHaveCount(0)
  const nav = page.getByTestId('feature-section-nav')
  await expect(nav.getByTestId('section-nav-acceptance')).toHaveCount(0)
  await expect(nav.getByTestId('section-nav-status')).toHaveCount(0)
  await expect(nav).not.toContainText('Done when')
  await expect(nav).not.toContainText('Status')
})

test('test_overview_facts_keep_cost_line', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('fact-tasks')).toContainText('1 of 1 tasks done')
  await expect(page.getByTestId('fact-defects')).toBeVisible()
  await expect(page.getByTestId('fact-cost')).toContainText('$41.90')
  await expect(page.getByTestId('fact-cost')).toContainText('across 1 declared session.')
  await expect(page.getByTestId('fact-cost')).not.toContainText('human prompts')
})

test('test_overview_lists_tasks', async ({ page }) => {
  const tasks = [task(81, { status: 'done', title: 'first' }), task(82, { status: 'running', title: 'second' }),
    task(83, { title: 'third' })]
  await stub(page, { tasks })
  const reads = []
  page.on('request', (req) => {
    const url = new URL(req.url())
    if (req.method() === 'GET' && url.pathname === '/api/tasks' && url.searchParams.get('feature_id') === '242') {
      reads.push(url.search)
    }
  })
  await page.goto('/features/242')

  const rows = page.getByTestId('overview-tasks').getByTestId('overview-task')
  await expect(rows).toHaveCount(3)
  await expect(rows.nth(0)).toContainText('#81')
  await expect(rows.nth(0)).toContainText('first')
  await expect(rows.nth(0).locator('[data-status="done"]').first()).toBeVisible()
  await expect(rows.nth(1)).toContainText('#82')
  await expect(rows.nth(1).locator('.ov-task-status')).toHaveAttribute('data-status', 'running')
  await expect(rows.nth(1).locator('.ov-task-status')).toContainText('running')
  await expect(rows.nth(2)).toContainText('#83')
  await expect(page.getByTestId('overview-tasks-all')).toHaveCount(0)
  await expect(page.getByTestId('fact-tasks')).toContainText('1 of 3 tasks done')
  expect(reads).toHaveLength(1)
  expect(reads[0]).toContain('sort=created:asc')

  await rows.nth(1).click()
  await expect(page).toHaveURL(/\/tasks\/82$/)
})

test('test_overview_tasks_truncate_to_workbench', async ({ page }) => {
  const tasks = Array.from({ length: 10 }, (_, i) => task(90 + i))
  await stub(page, { tasks })
  await page.goto('/features/242')

  const rows = page.getByTestId('overview-tasks').getByTestId('overview-task')
  await expect(rows).toHaveCount(8)
  await expect(rows.last()).toContainText('#97')
  const all = page.getByTestId('overview-tasks-all')
  await expect(all).toContainText('View all 10')
  await expect(all).toHaveAttribute('href', '/features/242/workbench#feature-tasks')
  await all.click()
  await expect(page.getByTestId('wb-section-tasks')).toBeInViewport()
  await expect(page.getByTestId('feature-tasks').locator('[data-task-id], .ft-row').first()).toBeVisible()
})

test('test_follow_up_button_on_overview_only', async ({ page }) => {
  await stub(page)
  await page.goto(workbenchPath(242, 'feature-related'))
  await expect(page.getByTestId('feature-related')).toBeVisible()
  await expect(page.getByTestId('related-new-follow-up')).toHaveCount(0)
  await expect(page.getByTestId('overview-new-follow-up')).toHaveCount(0)

  await page.goto('/features/242')
  const button = page.getByTestId('overview-new-follow-up')
  await expect(button).toBeVisible()
  await button.click()
  await expect(page.getByTestId('new-feature').getByTestId('declare-follows')).toContainText('#242')
})

test('test_follow_up_hidden_for_viewer', async ({ page }) => {
  await asViewer(page)
  await stub(page)
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-overview')).toBeVisible()
  await expect(page.getByTestId('overview-tasks')).toBeVisible()
  await expect(page.getByTestId('overview-new-follow-up')).toHaveCount(0)
})

test('test_follow_up_hidden_for_tracked_feature', async ({ page }) => {
  await stub(page, { body: ledger({ origin: 'linear', stage_live: false, external_ref: 'ENG-1' }) })
  await page.goto('/features/242')
  await expect(page.getByTestId('feature-overview')).toBeVisible()
  await expect(page.getByTestId('overview-new-follow-up')).toHaveCount(0)
})

test('test_overview_tasks_fit_a_phone — id beside status, title ellipsized', async ({ page }) => {
  const long = 'a task title long enough that it can never fit beside its status and id on a phone screen'
  await stub(page, { tasks: [task(81, { title: long, status: 'running' })] })
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto('/features/242')
  const row = page.getByTestId('overview-task')
  await expect(row).toBeVisible()
  const m = await row.evaluate((el) => {
    const box = (sel) => el.querySelector(sel).getBoundingClientRect()
    const pane = document.querySelector('.content-scroll')
    const title = el.querySelector('.ov-task-title')
    return {
      over: pane.scrollWidth - pane.clientWidth,
      sameLine: Math.abs(box('.ov-task-id').top - box('.ov-task-title').top) < 4,
      idInside: box('.ov-task-id').right <= el.getBoundingClientRect().right,
      idWidth: box('.ov-task-id').width,
      clipped: title.scrollWidth > title.clientWidth,
    }
  })
  expect(m.over).toBeLessThanOrEqual(1)
  expect(m.sameLine).toBe(true)
  expect(m.idInside).toBe(true)
  expect(m.idWidth).toBeGreaterThan(0)
  expect(m.clipped).toBe(true)
})

test.describe('pixel theme', () => {
  test.use({ pipelineTheme: 'pixel' })

  test('test_overview_lists_tasks under pixel — rows carry the theme rules', async ({ page }) => {
    await stub(page, { tasks: [task(81), task(82)] })
    await page.goto('/features/242')
    const rows = page.getByTestId('overview-task')
    await expect(rows).toHaveCount(2)
    const borders = () => page.evaluate(() => {
      const top = (el) => getComputedStyle(el).borderTopColor
      const probe = (v) => {
        const el = document.createElement('div')
        el.style.color = `var(${v})`
        document.querySelector('[data-testid=overview-tasks]').append(el)
        const c = getComputedStyle(el).color
        el.remove()
        return c
      }
      const r = [...document.querySelectorAll('[data-testid=overview-task]')]
      return [top(r[0]) === probe('--pl-frame'), top(r[1]) === probe('--pl-hair')]
    })
    await expect.poll(borders).toEqual([true, true])
  })
})

// ── D374: the facts rail follows the reading and folds away ─────────────────

test('test_overview_rail_stays_beside_a_scrolled_spec', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await stub(page)
  await page.goto('/features/242')
  await page.getByTestId('feature-spec-more').click()
  await expect(page.getByTestId('feature-facts')).toBeVisible()
  await page.locator('.content-scroll').evaluate(el => { el.scrollTop = el.scrollHeight })
  await expect.poll(() => page.locator('.content-scroll').evaluate(el => el.scrollTop)).toBeGreaterThan(800)
  const pane = await page.locator('.content-scroll').boundingBox()
  const rail = await page.getByTestId('feature-facts').boundingBox()
  expect(rail.y).toBeGreaterThanOrEqual(pane.y)
  expect(rail.y).toBeLessThan(pane.y + 200)
  expect(rail.y + rail.height).toBeLessThanOrEqual(pane.y + pane.height + 1)
})

test('test_overview_rail_folds_to_widen_the_spec', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  await stub(page)
  await page.goto('/features/242')
  const body = page.getByTestId('feature-spec-body')
  await expect(body).toBeVisible()
  const before = (await body.boundingBox()).width
  await page.getByTestId('overview-rail-collapse').click()
  await expect(page.getByTestId('feature-facts')).toHaveCount(0)
  const mini = page.getByTestId('feature-facts-mini')
  await expect(mini).toBeVisible()
  await expect(mini.getByTestId('fact-mini-tasks')).toContainText('1/1')
  await expect(mini.getByTestId('fact-mini-cost')).toContainText('$41.90')
  await expect(mini.getByTestId('fact-mini-defects')).toContainText('1')
  expect((await mini.boundingBox()).width).toBeLessThan(80)
  await expect.poll(async () => (await body.boundingBox()).width).toBeGreaterThan(before + 150)
  await page.reload()
  await expect(page.getByTestId('feature-facts-mini')).toBeVisible()
  await page.getByTestId('overview-rail-expand').click()
  await expect(page.getByTestId('feature-facts')).toBeVisible()
  await expect(page.getByTestId('feature-facts-mini')).toHaveCount(0)
})

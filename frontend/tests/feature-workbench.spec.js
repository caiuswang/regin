/**
 * The feature page as the pipeline's single workbench.
 *
 * Three edges that were already closed in the data layer and open in the
 * browser: the spec the feature was declared with, the tasks that are its
 * steps, and the defects blamed on it. Stubbed, because every assertion is
 * about what the page renders and what it sends — a live database would turn
 * a rendering regression into an empty list.
 *
 * The defects block is deliberately the SAME component the task page mounts.
 * The one reading it adds is a feature with no task at all: a shape the model
 * allows and can ship, which until now had no way to report a bug from the
 * browser at all.
 */
import { test, expect } from './auth-fixture.js'
import { openSection, workbenchPath } from './feature-page.js'

// The rich face is the default editor now; these specs drive the source one.
test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    localStorage.setItem('regin_editor_mode', 'source')
    localStorage.setItem('regin_editor_mode:compose', 'source')
  })
})

const SPEC = '## Intent\nthree edges the data layer already has'

function ledger(over = {}) {
  return {
    id: 242, title: 'Feature workbench', origin: 'native',
    external_ref: null, external_url: null, sync_error: null,
    body: SPEC,
    stage: {
      stage: 'building', blurb: 'being built',
      rounds: 1, claimed_at: null, open_defects: 0, escapes: 0,
    },
    synced_at: null, stage_live: true,
    cost: { usd: 41.9, sessions: 3, recalled: 1, shared: 0, gaps: {} },
    work_time: { active_work_ms: 5_400_000, gaps: {} },
    tokens: { input: 1200, output: 3400 },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0 },
    coverage: {
      declared_sessions: 13, all_sessions: 2935,
      declared_usd: 57.24, all_usd: 23251.49,
    },
    ...over,
  }
}

function task(over = {}) {
  return {
    id: 71, title: 'wire the spec block', body: '', status: 'idea',
    source: 'web', tags: [], links: [], priority: 'none', priority_rank: 4,
    project_id: null, feature_id: 242, assignee: null, assignee_name: null,
    external_id: null, created_by: 1, created_at: '2026-09-14 10:00:00',
    updated_at: '2026-09-14 10:00:00', images: [], run_count: 0,
    ...over,
  }
}

function defect(over = {}) {
  return {
    id: 149, feature_id: 242, feature_title: 'Feature workbench',
    symptom: 'the spec is write-only from the browser',
    status: 'open', round: 1, blamed_event_kind: null, missing_check: null,
    suspect_paths: [], fix_task_id: null,
    opened_at: '2026-09-14 12:00:00', closed_at: null,
    ...over,
  }
}

/** Stub the three reads the page fires on mount. */
async function stub(page, { body = ledger(), tasks = [], defects = [] } = {}) {
  await page.route(/\/api\/features\/\d+$/, async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    await route.fulfill({ json: body })
  })
  await page.route('**/api/tasks?**', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    await route.fulfill({ json: { items: tasks, next_cursor: null } })
  })
  await page.route('**/api/defects?feature_id=*', (route) =>
    route.fulfill({ json: { items: defects, scope: 'feature' } }))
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

// ── spec ──────────────────────────────────────────────────────

test('the feature page shows the spec it was declared with', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')

  await expect(page.getByTestId('feature-spec')).toContainText(
    'three edges the data layer already has')
})

test('a feature declared with no spec says so rather than rendering blank',
  async ({ page }) => {
    await stub(page, { body: ledger({ body: null }) })
    await page.goto('/features/242')

    await expect(page.getByTestId('feature-spec-empty')).toBeVisible()
  })

test('the spec can be edited in place', async ({ page }) => {
  const patched = []
  await stub(page)
  await page.route(/\/api\/features\/\d+$/, async (route) => {
    if (route.request().method() !== 'PATCH') return route.fallback()
    patched.push(route.request().postDataJSON())
    await route.fulfill({ json: ledger({ body: '## Intent\nrewritten' }) })
  })
  await page.goto('/features/242')

  await page.getByTestId('feature-spec-edit').click()
  await page.getByTestId('feature-spec-input').fill('## Intent\nrewritten')
  await page.getByTestId('feature-spec-save').click()

  expect(patched).toEqual([{ body: '## Intent\nrewritten' }])
  // Read back from the response, not from the local draft: what the page
  // shows after a save must be what the server stored.
  await expect(page.getByTestId('feature-spec')).toContainText('rewritten')
  await expect(page.getByTestId('feature-spec-input')).toHaveCount(0)
})

// ── tasks ─────────────────────────────────────────────────────

test('the feature page lists its tasks and links to each', async ({ page }) => {
  const asked = []
  await stub(page)
  await page.route('**/api/tasks?**', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    asked.push(route.request().url())
    await route.fulfill({
      json: {
        items: [task(), task({ id: 72, title: 'move the defects card' })],
        next_cursor: null,
      },
    })
  })
  await page.goto(workbenchPath(242))

  const list = page.getByTestId('feature-tasks-list')
  await expect(list).toContainText('wire the spec block')
  await expect(list).toContainText('move the defects card')
  await expect(list.locator('a').first()).toHaveAttribute('href', '/tasks/71')
  // Scoped server-side. A client-side filter over one page answers a
  // different question than the heading claims.
  expect(asked.some((u) => u.includes('feature_id=242'))).toBe(true)
})

test('a feature with no task says so rather than hiding the block',
  async ({ page }) => {
    await stub(page)
    await page.goto(workbenchPath(242))

    await expect(page.getByTestId('feature-tasks-empty')).toBeVisible()
  })

test('a task created here arrives under this feature', async ({ page }) => {
  const posted = []
  const stored = []
  await stub(page)
  await page.route('**/api/tasks?**', async (route) => {
    if (route.request().method() !== 'GET') return route.fallback()
    await route.fulfill({ json: { items: stored.slice(), next_cursor: null } })
  })
  await page.route('**/api/tasks', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    const sent = route.request().postDataJSON()
    posted.push(sent)
    const row = task({ title: sent.title })
    stored.push(row)
    await route.fulfill({ status: 201, json: { task: row } })
  })
  await page.goto(workbenchPath(242))

  await expect(page.getByTestId('feature-tasks-empty')).toBeVisible()
  await page.getByTestId('feature-new-task').click()
  await expect(page.getByTestId('task-composer-feature-chosen')).toContainText('#242')
  await page.getByTestId('task-title').fill('wire the spec block')
  await page.getByTestId('task-submit').click()

  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0].title).toBe('wire the spec block')
  expect(posted[0].feature_id).toBe(242)
  // The list is the record. A created task that does not appear in it is
  // indistinguishable from one that was dropped.
  await expect(page.getByTestId('feature-tasks-list'))
    .toContainText('wire the spec block')
})

// ── defects ───────────────────────────────────────────────────

test('the feature page lists the defects blamed on it', async ({ page }) => {
  await stub(page, {
    defects: [defect(), defect({ id: 150, symptom: 'the tasks block is absent' })],
  })
  await page.goto(workbenchPath(242))

  const list = page.getByTestId('feature-defects-list')
  await expect(list).toContainText('the spec is write-only from the browser')
  await expect(list).toContainText('the tasks block is absent')
  await expect(list).toContainText('#149')
})

test('a defect can be reported from a feature with no task', async ({ page }) => {
  const posted = []
  const stored = []
  await stub(page)
  await page.route('**/api/defects?feature_id=*', (route) =>
    route.fulfill({ json: { items: stored.slice(), scope: 'feature' } }))
  await page.route('**/api/defects', async (route) => {
    if (route.request().method() !== 'POST') return route.fallback()
    posted.push(route.request().postDataJSON())
    const row = defect({ symptom: posted[posted.length - 1].symptom })
    stored.push(row)
    await route.fulfill({ status: 201, json: { outcome: 'opened', defect: row } })
  })
  await page.goto(workbenchPath(242))

  // The shape this whole edge exists for: no task, and a bug to report anyway.
  await expect(page.getByTestId('feature-tasks-empty')).toBeVisible()
  await expect(page.getByTestId('feature-defects-empty')).toBeVisible()

  await page.getByTestId('feature-report-defect').click()
  // The shell's dialog, not a second form: it carries the fields every other
  // report entry does.
  await expect(page.getByTestId('new-defect-feature-chosen')).toContainText('#242')
  await expect(page.getByTestId('new-defect-paths')).toBeVisible()
  await expect(page.getByTestId('feature-defects').locator('form')).toHaveCount(0)
  await page.getByTestId('new-defect-symptom').fill('the gutter folds')
  await page.getByTestId('new-defect-submit').click()

  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).toEqual({ symptom: 'the gutter folds', feature_id: 242, suspect_paths: [] })
  await expect(page.getByTestId('flash')).toContainText('Defect #149 reported on feature #242')
  await expect(page.getByTestId('feature-defects-list'))
    .toContainText('the gutter folds')
})

// ── role ──────────────────────────────────────────────────────

test('a viewer sees no edit, no new task and no report control',
  async ({ page }) => {
    await asViewer(page)
    await stub(page, { tasks: [task()], defects: [defect()] })
    await page.goto(workbenchPath(242, 'feature-spec'))

    // Every read still renders — the split guards write-accidents, not
    // read-secrets.
    await expect(page.getByTestId('feature-spec')).toContainText(
      'three edges the data layer already has')
    await expect(page.getByTestId('feature-tasks-list')).toContainText(
      'wire the spec block')
    await expect(page.getByTestId('feature-defects-list')).toContainText('#149')

    await expect(page.getByTestId('feature-spec-edit')).toHaveCount(0)
    await expect(page.getByTestId('feature-new-task')).toHaveCount(0)
    await expect(page.getByTestId('feature-report-defect')).toHaveCount(0)
  })

// ── the defects head ──────────────────────────────────────────

test('the defects head is no taller than its controls',
  async ({ page }) => {
    await stub(page, { defects: [defect()] })
    await page.goto(workbenchPath(242))

    // On the workbench the section heading names the card, so the card's own
    // title is hidden and must not leave its margin behind in the row.
    const head = page.getByTestId('feature-defects').locator('.td-head')
    await expect(head.locator('h2')).toBeHidden()
    const button = page.getByTestId('feature-report-defect')
    const [h, b] = await Promise.all([head, button].map((el) => el.boundingBox()))

    expect(h.height).toBeLessThanOrEqual(b.height + 1)
  })

// ── the defect row's actions ──────────────────────────────────

/** The row's un-nested buttons, excluding the overflow trigger. */
function primaries(row) {
  return row.locator('.acts > .row > button:not([data-testid^="defect-more-"])')
}

test('a defect row shows one primary action, not five', async ({ page }) => {
  await stub(page, {
    defects: [defect(), defect({ id: 150, status: 'closed', round: 1,
                                 missing_check: 'test_x', fix_task_id: 205 })],
  })
  await page.goto(workbenchPath(242))
  // The verbs are behind each row's one-line head.
  await page.getByTestId('defect-toggle-149').click()
  await page.getByTestId('defect-toggle-150').click()

  const open = page.getByTestId('feature-defects-list').locator('li', { hasText: '#149' })
  await expect(primaries(open)).toHaveCount(1)
  await expect(primaries(open)).toHaveText('Close')
  await expect(open.getByTestId('defect-more-149')).toBeVisible()

  const closed = page.getByTestId('feature-defects-list').locator('li', { hasText: '#150' })
  await expect(primaries(closed)).toHaveCount(1)
  await expect(primaries(closed)).toHaveText('Reopen')
})

test('every secondary action is still reachable from the row menu',
  async ({ page }) => {
    const posted = []
    await stub(page, { defects: [defect()] })
    await page.route('**/api/defects/149/*', async (route) => {
      posted.push([new URL(route.request().url()).pathname,
                   route.request().postDataJSON()])
      await route.fulfill({ json: { defect: defect({ fix_task_id: 300 }) } })
    })
    await page.goto(workbenchPath(242))
    const row = page.getByTestId('feature-defects-list').locator('li', { hasText: '#149' })
    await row.getByTestId('defect-toggle-149').click()
    const more = row.getByTestId('defect-more-149')

    await page.route(/\/api\/features\?/, route => route.fulfill({ json: {
      items: [{ id: 81, title: 'The ledger', stage: 'building' }], pagination: { total: 1 } } }))
    await page.route(/\/api\/defects\?status=open/, route => route.fulfill({ json: {
      items: [defect({ id: 17 })], pagination: { total: 1 } } }))

    await more.click()
    await page.getByRole('menuitem', { name: 'Link to a task…' }).click()
    await row.locator('#f-149').fill('12')
    await row.getByTestId('defect-fix-item-submit-149').click()
    await expect.poll(() => posted.length).toBeGreaterThan(0)
    expect(posted.pop()).toEqual(['/api/defects/149/fix-item', { task_id: 12 }])

    // The feature is picked from a server search, never typed as an id.
    await more.click()
    await page.getByRole('menuitem', { name: 'Re-attribute' }).click()
    await row.getByTestId('defect-attribute-picker-149').click()
    await row.getByTestId('defect-attribute-picker-149-option-81').click()
    await row.getByTestId('defect-attribute-submit-149').click()
    await expect.poll(() => posted.length).toBeGreaterThan(0)
    expect(posted.pop()).toEqual(['/api/defects/149/attribute', { feature_id: 81 }])

    // The keeper is picked, previewed, then confirmed.
    await more.click()
    await page.getByRole('menuitem', { name: 'Merge into…' }).click()
    await row.getByTestId('merge-option-17').click()
    await row.getByTestId('merge-confirm').click()
    await expect.poll(() => posted.length).toBeGreaterThan(0)
    expect(posted.pop()).toEqual(['/api/defects/149/merge', { into: 17 }])

    await more.click()
    await page.getByRole('menuitem', { name: 'Create fix task' }).click()
    await expect.poll(() => posted.length).toBe(1)
    expect(posted[0]).toEqual(['/api/defects/149/fix-item', { create: true }])
  })

test('a defect that already has a fix task is not offered a second',
  async ({ page }) => {
    await stub(page, { defects: [defect({ fix_task_id: 205 })] })
    await page.goto(workbenchPath(242))
    await page.getByTestId('defect-toggle-149').click()
    await page.getByTestId('defect-more-149').click()

    await expect(page.getByRole('menuitem', { name: 'Move to another task…' })).toBeVisible()
    await expect(page.getByRole('menuitem', { name: 'Create fix task' })).toHaveCount(0)
  })

test('a defect row on its own feature page does not repeat the feature title',
  async ({ page }) => {
    await stub(page, { defects: [defect()] })
    await page.goto(workbenchPath(242))

    const list = page.getByTestId('feature-defects-list')
    await expect(list).toContainText('the spec is write-only from the browser')
    await expect(list).not.toContainText('Feature workbench')
  })

test('tasks, defects and sessions rows share one row grammar', async ({ page }) => {
  await stub(page, {
    body: ledger({ sessions: { rows: [{
      trace_id: 'abcdef0123456789', short_trace: 'abcdef01', date: '2026-09-25',
      title: '/goal-verified-treenav', is_primary: true, provenance: 'run',
      task_id: 205, round: 1, cost_usd: 1.55,
    }], gaps: {} } }),
    tasks: [task({ fixes_defects: [149] })],
    defects: [defect()],
  })
  await page.goto(workbenchPath(242))
  await openSection(page, 'sessions')

  const metrics = (loc) => loc.evaluate((el) => {
    const s = getComputedStyle(el)
    return [s.paddingTop, s.paddingLeft, s.borderBottomWidth,
            s.borderTopLeftRadius, s.fontSize]
  })
  const taskRow = page.getByTestId('feature-tasks-list').locator('li').first()
  const defectRow = page.getByTestId('feature-defects-list').locator('li').first()
  const sessionRow = page.locator('#feature-sessions li').first()
  // Each list's last row drops its divider, so compare them as last rows.
  const want = await metrics(taskRow)
  expect(await metrics(defectRow)).toEqual(want)
  expect(await metrics(sessionRow)).toEqual(want)

  const tag = (loc) => loc.evaluate((el) => {
    const s = getComputedStyle(el)
    return [s.fontSize, s.borderTopLeftRadius, s.paddingLeft, s.paddingTop]
  })
  const taskTag = taskRow.getByTestId('feature-task-fixes-71-149')
  const defectTag = defectRow.locator('.ledger-tag').first()
  const sessionTag = sessionRow.getByRole('link', { name: 'task #205' })
  const tagWant = await tag(taskTag)
  expect(await tag(defectTag)).toEqual(tagWant)
  expect(await tag(sessionTag)).toEqual(tagWant)
})

test('a row\'s secondary action waits for hover; its primary does not',
  async ({ page }) => {
    await stub(page, { defects: [defect()] })
    await page.goto(workbenchPath(242))
    const row = page.getByTestId('feature-defects-list').locator('li').first()
    const opacity = (loc) => loc.evaluate((el) => getComputedStyle(el).opacity)
    await row.getByTestId('defect-toggle-149').click()
    await page.evaluate(() => document.activeElement?.blur())

    await page.mouse.move(0, 0)
    await expect.poll(() => opacity(row.getByTestId('defect-more-149'))).toBe('0.35')
    expect(await opacity(row.getByRole('button', { name: 'Close' }))).toBe('1')
    await row.hover()
    await expect.poll(() => opacity(row.getByTestId('defect-more-149'))).toBe('1')
  })

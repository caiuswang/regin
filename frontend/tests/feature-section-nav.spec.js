/**
 * The feature page's two jump surfaces (F184): the overview's sticky strip —
 * three in-page anchors, then plain links into the workbench — and the
 * workbench's grouped index with each section's count, which unfolds the
 * section it jumps to. Plus the workbench head's inline Project picker.
 *
 * Every read the page fires is stubbed, so the counts asserted here are the
 * ones this file seeded — a count that drifted from its section would show as
 * a mismatch against these fixtures, not as an empty database.
 */
import { test, expect } from './auth-fixture.js'
import { overviewPath, workbenchPath } from './feature-page.js'

const FID = 242
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==',
  'base64')

const PARA = 'The page needs a table of contents that a reader can jump through. '.repeat(3)
const BODY = [
  '# Spec', '', 'The page needs a table of contents.', '',
  '## Intent', '', PARA, '',
  '## Shape', '', PARA, '',
  '## Rules', '', PARA, '',
  // Long enough to climb to the top of the pane: the last section on a
  // page can only be scrolled under the strip if the page runs on past it.
  '## Done when', '',
  ...Array.from({ length: 30 }, (_, i) => `- acceptance item ${i + 1}`),
].join('\n')

function sessionRow(i) {
  return {
    trace_id: `trace${String(i).padStart(12, '0')}`, short_trace: `trace${i}`,
    date: '2026-09-01', title: `session ${i}`, cost_usd: 1,
    provenance: 'declared', round: 1, is_primary: i === 0,
  }
}

function ledger(overrides = {}) {
  return {
    id: FID, title: 'Section index', origin: 'native',
    body: BODY,
    external_ref: null, external_url: null, sync_error: null,
    project_id: 1, project_name: 'regin',
    stage: {
      stage: 'building', blurb: 'in progress', rounds: 1,
      claimed_at: null, open_defects: 1, escapes: 0,
    },
    synced_at: null, stage_live: true, verbs: [], ship_check: null,
    next_step: null, slice_tasks: 3,
    images: [{ idx: 1 }, { idx: 2 }],
    cost: { usd: 9, sessions: 9, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 60_000, gaps: {} },
    tokens: {},
    sessions: { rows: Array.from({ length: 9 }, (_, i) => sessionRow(i)), gaps: {} },
    defects: { open: 1, total: 5, escapes: 0, gaps: {} },
    coverage: { declared_sessions: 9, all_sessions: 100, declared_usd: 9, all_usd: 100 },
    ...overrides,
  }
}

function task(id, status) {
  return {
    id, title: `step ${id}`, status, kind: 'task', feature_id: FID,
    created_at: '2026-09-01 00:00:00', updated_at: '2026-09-01 00:00:00',
  }
}

const TASKS = [
  task(1, 'done'), task(2, 'done'), task(3, 'done'),
  task(4, 'idea'), task(5, 'idea'), task(6, 'running'), task(7, 'failed'),
]

function slice(n, taskId) {
  return {
    n, title: `slice ${n}`, tests: [], depends_on: [], base: 'master',
    task_id: taskId, task_status: taskId ? 'done' : null,
    fixes_defects: [], fixes_open_defects: [],
  }
}

const SLICES = [slice('S1', 1), slice('S2', 2), slice('S3', null)]

function run(taskId, merged) {
  return {
    branch: `f242/s${taskId}`, base: 'master', task_id: taskId, last_run_id: taskId,
    worktree_path: null, exists: true, merged_into_base: merged,
  }
}

const RUNS = [run(1, true), run(2, false)]

function defect(id, status) {
  return {
    id, symptom: `defect ${id}`, status, feature_id: FID,
    opened_at: '2026-09-01 00:00:00', updated_at: '2026-09-01 00:00:00',
  }
}

async function stub(page, { body = ledger(), patch = null } = {}) {
  await page.route(new RegExp(`/api/features/${FID}$`), async (route) => {
    if (route.request().method() === 'PATCH' && patch) return patch(route)
    return route.fulfill({ json: body })
  })
  await page.route(new RegExp(`/api/features/${FID}/slices$`), route => route.fulfill({
    json: { sliceable: false, refusal: null, tail_missing: false, rows: SLICES },
  }))
  await page.route(new RegExp(`/api/features/${FID}/branches$`), route => route.fulfill({
    json: { integration: { name: '', source: null, exists: false, merged_into_default: null },
            runs: RUNS },
  }))
  await page.route(new RegExp(`/api/features/${FID}/images/\\d+$`), route => route.fulfill({
    body: PNG, contentType: 'image/png',
  }))
  await page.route('**/api/tasks?**', route => route.fulfill({
    json: { items: TASKS, next_cursor: null },
  }))
  await page.route('**/api/defects?feature_id=*', route => route.fulfill({
    json: {
      items: [defect(1, 'open'), ...[2, 3, 4, 5].map(i => defect(i, 'fixed'))],
      scope: 'feature', pagination: { total: 5 },
    },
  }))
  await page.route('**/api/repos', route => route.fulfill({
    json: { repos: [{ id: 1, name: 'regin' }, { id: 2, name: 'claude-term' }] },
  }))
}


async function asViewer(page) {
  await page.addInitScript(() => {
    const raw = localStorage.getItem('regin_auth_user')
    if (!raw) return
    const user = JSON.parse(raw)
    user.role = 'viewer'
    localStorage.setItem('regin_auth_user', JSON.stringify(user))
  })
}

/** Top of `sel` minus the bottom of the sticky strip `nav`, in the pane's frame. */
function gapUnder(page, nav, sel) {
  return page.evaluate(([n, s]) => Math.round(document.querySelector(s).getBoundingClientRect().top
    - document.querySelector(`[data-testid=${n}]`).getBoundingClientRect().bottom), [nav, sel])
}

/** Top of `sel` below the scroll pane's top edge. */
function belowPaneTop(page, sel) {
  return page.evaluate(s => Math.round(document.querySelector(s).getBoundingClientRect().top
    - document.querySelector('.content-scroll').getBoundingClientRect().top), sel)
}

const labelsOf = async (locator) => (await locator.allInnerTexts())
  .map(t => t.replace(/\s+/g, ' ').trim())

// ── overview strip ───────────────────────────────────────────

test('test_overview_nav_anchors_then_workbench_links', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 })
  await stub(page)
  await page.goto('/overview')
  await page.goto(overviewPath(FID))

  const nav = page.getByTestId('feature-section-nav')
  await expect(page.getByTestId('fact-tasks')).toContainText('3 of 7 tasks done')
  expect(await labelsOf(nav.locator('.fsn-link'))).toEqual([
    'Spec', 'Done when', 'Status', 'Tasks', 'Defects', 'Sessions', 'Slices'])
  // The workbench's counts are drawn there, once — never copied onto the strip.
  await expect(nav.locator('.fsn-count')).toHaveCount(0)
  for (const [key, anchor] of [['tasks', 'feature-tasks'], ['defects', 'feature-defects'],
    ['sessions', 'feature-sessions'], ['slices', 'slices']]) {
    await expect(page.getByTestId(`section-nav-wb-${key}`))
      .toHaveAttribute('href', `/features/${FID}/workbench#${anchor}`)
  }

  // Directly under the title block, before the spec.
  expect(await page.evaluate(() => document.querySelector('[data-testid=feature-overview] > header')
    .nextElementSibling.dataset.testid)).toBe('feature-section-nav')

  await page.getByTestId('section-nav-acceptance').click()
  await expect(page).toHaveURL(new RegExp(`/features/${FID}#overview-acceptance$`))
  await expect(page.getByTestId('section-nav-acceptance')).toHaveAttribute('aria-current', 'location')
  await expect.poll(() => gapUnder(page, 'feature-section-nav', '#overview-acceptance'))
    .toBeGreaterThanOrEqual(0)
  await expect.poll(() => gapUnder(page, 'feature-section-nav', '#overview-acceptance'))
    .toBeLessThan(24)
  // The strip stays put while the page scrolls under it.
  await expect(nav).toBeInViewport()
  expect(await belowPaneTop(page, '[data-testid=feature-section-nav]')).toBe(0)

  // Replace, not push: Back leaves the page rather than walking the jumps.
  await page.goBack()
  await expect(page).toHaveURL(/\/overview/)
})

test('test_overview_nav_current_on_scroll', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 })
  await stub(page)
  await page.goto(overviewPath(FID))
  await expect(page.getByTestId('feature-spec-body')).toBeVisible()

  await expect(page.getByTestId('section-nav-spec')).toHaveAttribute('aria-current', 'location')

  // Scrolled by the pane itself, not by the strip: the observer has to notice.
  await page.evaluate(() => document.getElementById('overview-acceptance')
    .scrollIntoView({ block: 'start' }))
  await expect(page.getByTestId('section-nav-acceptance')).toHaveAttribute('aria-current', 'location')
  await expect(page.locator('[data-testid=feature-section-nav] [aria-current]')).toHaveCount(1)
})

test('test_overview_nav_pin_released_by_scrolling_up', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 })
  await stub(page)
  await page.goto(overviewPath(FID))
  await expect(page.getByTestId('feature-spec-body')).toBeVisible()

  await page.getByTestId('section-nav-acceptance').click()
  await expect(page.getByTestId('section-nav-acceptance')).toHaveAttribute('aria-current', 'location')

  // The reader scrolls back up by hand: the pin lets go and the line decides.
  const pane = page.locator('.content-scroll')
  await pane.hover()
  await page.mouse.wheel(0, -100000)
  await expect.poll(() => pane.evaluate(el => el.scrollTop)).toBe(0)
  await expect(page.getByTestId('section-nav-spec')).toHaveAttribute('aria-current', 'location')
})

test('test_overview_nav_workbench_link_lands_on_its_section', async ({ page }) => {
  await stub(page)
  await page.goto(overviewPath(FID))

  await page.getByTestId('section-nav-wb-sessions').click()
  await expect(page).toHaveURL(new RegExp(`/features/${FID}/workbench#feature-sessions$`))
  // Sessions is folded by default; arriving by its hash unfolds it.
  await expect(page.getByTestId('wb-toggle-sessions')).toHaveAttribute('aria-expanded', 'true')
  await expect(page.getByTestId('feature-sessions')).toBeInViewport()
  await expect.poll(() => belowPaneTop(page, '#wb-section-sessions')).toBeGreaterThanOrEqual(0)
})

test('test_overview_outline_rides_in_the_strip', async ({ page }) => {
  await stub(page)
  await page.goto(overviewPath(FID))
  await expect(page.getByTestId('feature-section-nav').getByTestId('outline-toggle')).toBeVisible()
  await expect(page.getByTestId('feature-spec').getByTestId('outline-toggle')).toHaveCount(0)

  // The workbench has no strip to carry it: there it rides the Spec section's heading row.
  await page.goto(workbenchPath(FID, 'feature-spec'))
  await expect(page.locator('[data-testid="wb-section-spec"] .wbs-head').getByTestId('outline-toggle')).toBeVisible()
})

// ── workbench index ──────────────────────────────────────────

test('test_workbench_nav_counts_and_jump', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 700 })
  await stub(page)
  await page.goto('/overview')
  await page.goto(workbenchPath(FID))

  const nav = page.getByTestId('workbench-nav')
  await expect(page.getByTestId('wb-nav-tasks')).toContainText('3/7')
  await expect(page.getByTestId('wb-nav-slices')).toContainText('2/3')
  await expect(page.getByTestId('wb-nav-branch')).toContainText('1/2')
  expect(await labelsOf(nav.locator('.wb-group-label'))).toEqual(['PLAN', 'BUILD', 'CHECK', 'CONTEXT'])
  expect(await labelsOf(nav.locator('.wb-link'))).toEqual([
    'Spec', 'Slices 2/3', 'Images 2', 'Tasks 3/7', 'Branch 1/2', 'Defects 1/5', 'Sessions 9', 'Related'])
  // An open defect is the alarm on its count.
  await expect(page.getByTestId('wb-nav-defects').locator('.wb-count')).toHaveClass(/is-alarm/)

  // Slices is folded; the jump unfolds it and lands it at the pane's top.
  await expect(page.getByTestId('wb-toggle-slices')).toHaveAttribute('aria-expanded', 'false')
  await page.getByTestId('wb-nav-slices').click()
  await expect(page).toHaveURL(new RegExp(`/features/${FID}/workbench#slices$`))
  await expect(page.getByTestId('wb-toggle-slices')).toHaveAttribute('aria-expanded', 'true')
  await expect(page.locator('#wb-section-slices')).toBeInViewport()
  await expect.poll(() => belowPaneTop(page, '#wb-section-slices')).toBeGreaterThanOrEqual(0)
  await expect.poll(() => belowPaneTop(page, '#wb-section-slices')).toBeLessThan(80)
  // The index stays beside the sections while they scroll.
  await expect(nav).toBeInViewport()

  await page.getByTestId('wb-nav-defects').click()
  await expect(page).toHaveURL(/\/workbench#feature-defects$/)
  await expect(page.locator('#feature-defects')).toBeInViewport()

  await page.goBack()
  await expect(page).toHaveURL(/\/overview/)
})

test('test_workbench_nav_zero_defects_is_no_alarm', async ({ page }) => {
  await stub(page, { body: ledger({
    stage: { stage: 'building', blurb: '', rounds: 1, claimed_at: null, open_defects: 0, escapes: 0 },
    defects: { open: 0, total: 0, escapes: 0, gaps: {} },
  }) })
  await page.goto(workbenchPath(FID))
  await expect(page.getByTestId('wb-nav-defects')).toContainText('0/0')
  await expect(page.getByTestId('wb-nav-defects').locator('.wb-count')).not.toHaveClass(/is-alarm/)
  await expect(page.getByTestId('wb-summary-defects')).toHaveText('none reported')
})

test('test_workbench_images_anchor_arrival', async ({ page }) => {
  await stub(page)
  await page.goto(workbenchPath(FID, 'feature-images'))

  await expect(page.getByTestId('wb-toggle-images')).toHaveAttribute('aria-expanded', 'true')
  const card = page.locator('#feature-images')
  await expect(card).toHaveAttribute('data-testid', 'feature-images')
  await expect(card).toBeInViewport()
  // At the top of the pane, not above it; the cards above may still settle
  // their own async content after the arrival reveal, so the bound is loose.
  await expect.poll(() => belowPaneTop(page, '#wb-section-images')).toBeGreaterThanOrEqual(0)
  await expect.poll(() => belowPaneTop(page, '#wb-section-images')).toBeLessThan(80)
})

test('test_workbench_hash_on_the_overview_moves_to_the_workbench', async ({ page }) => {
  await stub(page)
  await page.goto(`${overviewPath(FID)}#feature-images`)
  await expect(page).toHaveURL(new RegExp(`/features/${FID}/workbench#feature-images$`))
  await expect(page.getByTestId('wb-toggle-images')).toHaveAttribute('aria-expanded', 'true')
  await expect(page.locator('#feature-images')).toBeInViewport()
})

// ── phone ────────────────────────────────────────────────────

async function stripMetrics(page, listSel, linkSel) {
  return page.evaluate(([l, a]) => {
    const pane = document.querySelector('.content-scroll')
    const list = document.querySelector(l)
    const links = [...list.querySelectorAll(a)]
    const tops = new Set(links.map(el => Math.round(el.getBoundingClientRect().top)))
    return {
      paneOverflow: pane.scrollWidth - pane.clientWidth,
      docOverflow: document.documentElement.scrollWidth - window.innerWidth,
      rows: tops.size,
      overflowX: getComputedStyle(list).overflowX,
    }
  }, [listSel, linkSel])
}

test('test_workbench_nav_phone_no_overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await stub(page)
  await page.goto(workbenchPath(FID))
  await expect(page.getByTestId('wb-nav-tasks')).toContainText('3/7')

  const m = await stripMetrics(page, '[data-testid=workbench-nav]', '.wb-link')
  expect(m.paneOverflow).toBeLessThanOrEqual(0)
  expect(m.docOverflow).toBeLessThanOrEqual(0)
  expect(m.rows).toBe(1)
  expect(m.overflowX).toBe('auto')

  // The last chip is reachable by scrolling the strip, and still jumps —
  // landing its section under the stuck strip, not behind it.
  await page.getByTestId('wb-nav-related').click()
  await expect(page).toHaveURL(/\/workbench#feature-related$/)
  await expect(page.getByTestId('wb-toggle-related')).toHaveAttribute('aria-expanded', 'true')
  await expect.poll(() => gapUnder(page, 'workbench-nav', '#wb-section-related'))
    .toBeGreaterThanOrEqual(0)
})

test('test_overview_nav_phone_no_overflow', async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  await stub(page)
  await page.goto(overviewPath(FID))
  await expect(page.getByTestId('fact-tasks')).toContainText('3 of 7')

  const m = await stripMetrics(page, '[data-testid=feature-section-nav] .fsn-list', '.fsn-link')
  expect(m.paneOverflow).toBeLessThanOrEqual(0)
  expect(m.docOverflow).toBeLessThanOrEqual(0)
  expect(m.rows).toBe(1)
  expect(m.overflowX).toBe('auto')

  await page.getByTestId('section-nav-acceptance').click()
  await expect(page).toHaveURL(/#overview-acceptance$/)
  await expect.poll(() => gapUnder(page, 'feature-section-nav', '#overview-acceptance'))
    .toBeGreaterThanOrEqual(0)
})

// ── project ──────────────────────────────────────────────────

test('test_overview_names_the_project_without_a_picker', async ({ page }) => {
  await stub(page)
  await page.goto(overviewPath(FID))
  await expect(page.getByTestId('overview-project')).toHaveText('regin')
  await expect(page.getByTestId('feature-project-select')).toHaveCount(0)
})

test('test_workbench_project_inline', async ({ page }) => {
  let sent = null
  await stub(page, {
    patch: async (route) => {
      sent = route.request().postDataJSON()
      return route.fulfill({ json: ledger({ project_id: 2, project_name: 'claude-term' }) })
    },
  })
  await page.goto(workbenchPath(FID))

  await expect(page.getByTestId('feature-project')).toHaveCount(0)
  const head = page.getByTestId('workbench-head')
  const inline = head.getByTestId('stage-project')
  await expect(inline.getByTestId('feature-project-select')).toContainText('regin')

  await inline.getByTestId('feature-project-select').click()
  await page.getByRole('option', { name: 'claude-term' }).click()
  await expect(inline.getByTestId('feature-project-saved')).toHaveText('Saved')
  expect(sent).toEqual({ project_id: 2 })
  await expect(inline.getByTestId('feature-project-select')).toContainText('claude-term')
  await expect(head.locator('[role=alert]')).toHaveCount(0)
})

test('test_workbench_project_inline refusal stays beside the control', async ({ page }) => {
  await stub(page, {
    patch: route => route.fulfill({ status: 409, json: { error: 'project 2 is archived' } }),
  })
  await page.goto(workbenchPath(FID))
  const inline = page.getByTestId('workbench-head').getByTestId('stage-project')
  await inline.getByTestId('feature-project-select').click()
  await page.getByRole('option', { name: 'claude-term' }).click()
  await expect(inline.getByTestId('feature-project-error')).toBeVisible()
  await expect(inline.getByTestId('feature-project-saved')).toHaveCount(0)
  // The page survives the refusal.
  await expect(page.getByTestId('workbench-nav')).toBeVisible()
})

test('test_workbench_project_inline viewer reads the name', async ({ page }) => {
  await asViewer(page)
  await stub(page)
  await page.goto(workbenchPath(FID))
  const inline = page.getByTestId('workbench-head').getByTestId('stage-project')
  await expect(inline.getByTestId('feature-project-static')).toHaveText('regin')
  await expect(inline.getByTestId('feature-project-select')).toHaveCount(0)
})

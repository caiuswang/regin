/**
 * A task row carries the sessions its runs produced, and a session whose title
 * is only a skill line reads as its task. Stubbed, like feature-ledger.spec.js:
 * every assertion is about rendering one payload, on both cards at once.
 */
import { test, expect } from './auth-fixture.js'
import { workbenchPath } from './feature-page.js'

const SESSIONS = [
  { trace_id: 'aaaaaaaa11', short_trace: 'aaaaaaaa', date: '2026-10-01',
    title: '/goal-verified-treenav', display_title: 'Build · the page',
    command: '/goal-verified-treenav', cost_usd: 1.5, provenance: 'run',
    round: null, is_primary: true, task_id: 7, task_title: 'Build · the page' },
  { trace_id: 'bbbbbbbb22', short_trace: 'bbbbbbbb', date: '2026-10-02',
    title: 'Retry after the build failed', display_title: 'Retry after the build failed',
    command: null, cost_usd: null, provenance: 'run',
    round: null, is_primary: true, task_id: 7, task_title: 'Build · the page' },
  { trace_id: 'cccccccc33', short_trace: 'cccccccc', date: '2026-10-03',
    title: 'Hand-declared spike', display_title: 'Hand-declared spike',
    command: null, cost_usd: 2.0, provenance: 'declared',
    round: 1, is_primary: true, task_id: null, task_title: null },
]

function ledger() {
  return {
    id: 135, title: 'Friendlier tasks', origin: 'native', body: 'spec',
    external_ref: null, external_url: null, sync_error: null,
    project_id: null, project_name: null, slice_tasks: 0, verbs: [],
    stage: { stage: 'building', blurb: 'being built', rounds: 1,
             claimed_at: null, open_defects: 0, escapes: 0 },
    stage_live: true,
    cost: { usd: 3.5, sessions: 3, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 60_000, gaps: {} },
    tokens: { input: 1, output: 1 },
    sessions: { rows: SESSIONS, gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0, gaps: {} },
    coverage: { declared_sessions: 3, all_sessions: 10, declared_usd: 3.5, all_usd: 10 },
  }
}

const TASKS = [
  { id: 7, title: 'Build · the page', status: 'doing', kind: 'build', run_count: 2 },
  { id: 8, title: 'Write spec', status: 'done', kind: 'spec', run_count: 0 },
]

const AGENTS = [
  ['claude', 'claude', 'session'], ['openai', 'codex', 'session'],
  ['kimi', 'kimi', 'session'], ['codebuddy', 'codebuddy', 'session'],
  ['workbuddy', 'workbuddy', 'session'], ['future-agent', 'generic', 'session'],
  [null, null, null], ['claude', 'claude', 'workflow'], ['codex', 'codex', 'llm-stage'],
]

for (const theme of ['classic', 'pixel']) {
  for (const locale of ['en', 'zh-CN']) {
    test(`test_feature_workbench_session_icons_match_global_sessions ${theme} ${locale}`, async ({ page }) => {
      const errors = []
      const rowFetches = []
      page.on('pageerror', error => errors.push(error.message))
      page.on('console', msg => { if (msg.type() === 'error') errors.push(msg.text()) })
      page.on('response', response => {
        if (response.status() >= 400) errors.push(`${response.status()} ${response.url()}`)
      })
      page.on('request', req => {
        if (/\/api\/sessions\//.test(new URL(req.url()).pathname)) rowFetches.push(req.url())
      })
      await page.addInitScript(({ theme, locale }) => {
        localStorage.setItem('regin_pipeline_theme', theme)
        localStorage.setItem('regin_locale', locale)
      }, { theme, locale })
      const sessions = AGENTS.map(([agent_type, agent_kind, origin], i) => ({
        ...SESSIONS[0], trace_id: `agent-${i}`, short_trace: `agent-${i}`,
        title: 'Claude gpt-5 kimi', display_title: 'Claude gpt-5 kimi', command: null,
        agent_type, agent_kind, origin, cost_usd: 1.5,
        status: 'ended', started_at: '2026-10-01T10:00:00', last_seen: '2026-10-01T11:00:00',
        repos: [], features: [], tags: [], span_count: 1, prompts: 1,
      }))
      await page.route('**/api/sessions?*', route => route.fulfill({ json: {
        items: sessions, sessions, pagination: { next_cursor: null, has_next: false, size: 50 },
        tag_counts: {}, builtin_tags: [], server_now: '2026-10-01T12:00:00',
      } }))
      await page.route(/\/api\/features\/135$/, route => route.fulfill({ json: {
        ...ledger(), sessions: { rows: sessions, gaps: {} },
      } }))
      await page.route('**/api/features/135/slices', route => route.fulfill({ json: { items: [] } }))
      await page.route('**/api/features/135/branches', route => route.fulfill({ json: { branches: [] } }))
      await page.goto('/trace/sessions')
      const globalIcons = page.locator('.srow .agent-icon')
      await expect(globalIcons).toHaveCount(sessions.length)
      const readIcons = locator => locator.evaluateAll(icons => icons.map(el => ({
        label: el.getAttribute('aria-label'), title: el.title,
        tone: [...el.classList].find(c => c.startsWith('agent-icon--') && !c.includes('size')),
        mark: el.querySelector('img')?.getAttribute('src') || el.querySelector('svg')?.innerHTML,
      })))
      const expected = await readIcons(globalIcons)
      await page.goto(workbenchPath(135, 'feature-sessions'))
      await page.getByTestId('feature-task-sessions-7').click()
      const evidence = page.locator('#feature-sessions .ev-row')
      const expanded = page.getByTestId('feature-task-sessions-list-7').locator('li')
      for (const width of [1440, 375]) {
        await page.setViewportSize({ width, height: 900 })
        for (const rows of [evidence, expanded]) {
          await expect(rows).toHaveCount(sessions.length)
          expect(await readIcons(rows.locator('.agent-icon'))).toEqual(expected)
          const hrefs = await rows.locator('a[href^="/trace/sessions/"]').evaluateAll(links => links.map(a => a.getAttribute('href')))
          expect(hrefs).toEqual(sessions.map(s => `/trace/sessions/${s.trace_id}`))
          const sizes = await rows.locator('.agent-icon').evaluateAll(icons => icons.map(el => el.getBoundingClientRect().width))
          expect(sizes.every(size => size >= 20)).toBe(true)
        }
      }
      expect(rowFetches).toEqual([])
      expect(errors).toEqual([])
    })
  }
}

test.beforeEach(async ({ page }) => {
  await page.route(/\/api\/features\/\d+$/, (route) => route.fulfill({ json: ledger() }))
  await page.route('**/api/tasks?**', (route) =>
    route.fulfill({ json: { items: TASKS, total: TASKS.length } }))
  await page.route('**/api/defects?feature_id=*', (route) =>
    route.fulfill({ json: { items: [], total: 0 } }))
})

test('a task row summarises its sessions and expands to them', async ({ page }) => {
  await page.goto(workbenchPath(135))

  const toggle = page.getByTestId('feature-task-sessions-7')
  // One of the two has no usage: the sum is a floor, said inside the number.
  await expect(toggle).toHaveText(/2 sessions · ≥ \$1\.50/)
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
  await expect(page.getByTestId('feature-task-sessions-list-7')).toHaveCount(0)
  // A task no run has touched carries no session control at all.
  await expect(page.getByTestId('feature-task-sessions-8')).toHaveCount(0)

  await toggle.click()
  const list = page.getByTestId('feature-task-sessions-list-7')
  await expect(toggle).toHaveAttribute('aria-expanded', 'true')
  await expect(list.locator('li')).toHaveCount(2)
  await expect(list.locator('li').nth(0)).toContainText('aaaaaaaa')
  await expect(list.locator('li').nth(0)).toContainText('/goal-verified-treenav')
  await expect(list.locator('li').nth(0)).toContainText('$1.50')
  await expect(list.locator('li').nth(1)).toContainText('Retry after the build failed')
  await expect(list.locator('li').nth(1)).toContainText('no usage')
  await expect(list.getByRole('link', { name: 'aaaaaaaa' }))
    .toHaveAttribute('href', '/trace/sessions/aaaaaaaa11')
})

test('a skill-line session reads as its task in the evidence list', async ({ page }) => {
  await page.goto(workbenchPath(135, 'feature-sessions'))

  const rows = page.locator('#feature-sessions .ev-row')
  await expect(rows).toHaveCount(3)
  const run = rows.nth(0)
  await expect(run.locator('.ev-title')).toHaveText('Build · the page')
  await expect(run.locator('.ev-cmd')).toHaveText('/goal-verified-treenav')
  await expect(run.getByRole('link', { name: 'task #7' })).toHaveAttribute('href', '/tasks/7')
  // A session with its own words keeps them, and wears no command chip.
  await expect(rows.nth(1).locator('.ev-title')).toHaveText('Retry after the build failed')
  await expect(rows.nth(1).locator('.ev-cmd')).toHaveCount(0)
  await expect(rows.nth(2).locator('.ev-title')).toHaveText('Hand-declared spike')
})

test('test_task_sessions_are_spaced_and_distinct', async ({ page }) => {
  await page.goto(workbenchPath(135))
  await page.getByTestId('feature-task-sessions-7').click()
  const list = page.getByTestId('feature-task-sessions-list-7')
  await expect(list.locator('li')).toHaveCount(2)

  const g = await list.evaluate((ul) => {
    const row = ul.closest('li')
    const title = row.querySelector('[data-cell="title"] .ft-name')
    const box = el => el.getBoundingClientRect()
    const items = [...ul.querySelectorAll(':scope > li')].map(box)
    const cs = getComputedStyle(ul)
    return {
      gapToTitle: box(ul).top - box(title).bottom,
      listLeft: box(ul).left, titleLeft: box(title).left,
      heights: items.map(r => r.height),
      rowGap: items[1].top - items[0].bottom,
      background: cs.backgroundColor, rail: cs.borderLeftWidth, railColor: cs.borderLeftColor,
      rowFont: parseFloat(getComputedStyle(ul.querySelector('li')).fontSize),
      titleFont: parseFloat(getComputedStyle(title).fontSize),
    }
  })
  expect(g.gapToTitle).toBeGreaterThanOrEqual(6)
  expect(g.heights.every(h => h >= 28) || g.rowGap >= 4).toBe(true)
  // Indented to the title column, not flush with the row's checkbox/id edge.
  expect(Math.abs(g.listLeft - g.titleLeft)).toBeLessThanOrEqual(1)
  expect(g.background !== 'rgba(0, 0, 0, 0)' || (g.rail === '2px' && g.railColor !== 'rgba(0, 0, 0, 0)')).toBe(true)
  expect(g.rowFont).toBeLessThan(g.titleFont)

  // Fields, link target and test ids are unchanged by the restyle.
  await expect(list.locator('li').nth(0)).toContainText('2026-10-01')
  await expect(list.getByRole('link', { name: 'aaaaaaaa' }))
    .toHaveAttribute('href', '/trace/sessions/aaaaaaaa11')
})

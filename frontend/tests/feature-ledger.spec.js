/**
 * The feature ledger page.
 *
 * The ledger payload is stubbed rather than seeded: every assertion here is
 * about how a figure and its qualifier survive being rendered, and binding
 * that to live data would make a rendering regression look like an empty
 * database.
 */
import { test, expect } from './auth-fixture.js'
import { openMoreMenu, workbenchPath } from './feature-page.js'

function ledger(overrides = {}) {
  return {
    id: 242, title: 'Feature ledger', origin: 'native',
    external_ref: null, external_url: null, sync_error: null,
    stage: {
      stage: 'shipped', blurb: 'completed and never walked back',
      rounds: 1, claimed_at: '2026-09-13 05:40:00',
      open_defects: 0, escapes: 0,
    },
    synced_at: null, stage_live: true,
    cost: { usd: 41.9, sessions: 3, recalled: 1, shared: 0, gaps: {} },
    work_time: { active_work_ms: 5_400_000, gaps: {} },
    tokens: { input: 1200, output: 3400 },
    sessions: {
      rows: [
        {
          trace_id: 'abcdef0123456789', short_trace: 'abcdef01',
          date: '2026-09-01', title: 'built the ledger',
          cost_usd: 41.9, provenance: 'declared', round: 1, is_primary: true,
        },
      ],
      gaps: { traceless_runs: 0 },
    },
    defects: { open: 0, total: 0, escapes: 0 },
    coverage: {
      declared_sessions: 13, all_sessions: 2935,
      declared_usd: 57.24, all_usd: 23251.49,
    },
    ...overrides,
  }
}

async function stub(page, body) {
  await page.route(/\/api\/features\/[^/?]+$/, (route) =>
    route.fulfill({ json: body }))
}

test('the cost fact carries its bound in the sentence', async ({ page }) => {
  await stub(page, ledger())
  await page.goto('/features/242')

  const fact = page.getByTestId('fact-cost')
  await expect(fact).toContainText('At most $41.90 and 1h 30m')
  await expect(fact).toContainText('across 1 declared session.')
  await expect(fact).not.toContainText('human prompts')
})

test('an empty ledger renders none declared, never $0.00', async ({ page }) => {
  const empty = ledger({
    cost: { usd: null, sessions: 0, recalled: 0, shared: 0, gaps: {} },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
  })
  await stub(page, empty)
  await page.goto('/features/242')

  // Both empty states NAME the wrong reading rather than avoiding it: a
  // reader who would have assumed $0.00 has to be told they are wrong.
  const fact = page.getByTestId('fact-cost')
  await expect(fact).toContainText('No session declared — not $0.00.')
  await expect(fact).not.toContainText('At most')

  await page.goto(workbenchPath(242, 'feature-sessions'))
  await expect(page.getByTestId('none-declared')).toContainText('$0.00')
  await expect(page.getByTestId('wb-summary-sessions')).toContainText('not $0.00')
})

test('gaps outnumbering the rows become ghost rows', async ({ page }) => {
  await stub(page, ledger({
    sessions: {
      rows: ledger().sessions.rows,
      gaps: { traceless_runs: 4 },
    },
  }))
  await page.goto(workbenchPath(242, 'feature-sessions'))

  const ghosts = page.locator('.ev-ghost')
  await expect(ghosts).toHaveCount(1)
  await expect(ghosts.first()).toContainText('×4')
  await expect(ghosts.first()).toContainText('traceless-runs')
})

test('a native feature says it is live and offers no refresh', async ({ page }) => {
  await stub(page, ledger())
  await page.goto(workbenchPath(242))

  // The stage is derived in this database, so there is nothing to be as-of
  // and nothing to fetch — and, unlike before, no "stage not fetched" either.
  const row = page.getByTestId('workbench-head').getByTestId('feature-stage-row')
  await expect(row.getByTestId('stage-live')).toBeVisible()
  await expect(row.locator('.badge')).toHaveCount(1)
  await expect(page.getByTestId('stage-freshness')).toHaveCount(0)
  await expect(page.getByTestId('refresh-stage')).toHaveCount(0)
  await expect(page.getByRole('button', { name: /Refresh/ })).toHaveCount(0)
})

test('a remote feature names its reference and offers the refresh',
  async ({ page }) => {
    await stub(page, ledger({
      origin: 'linear', external_ref: 'CAI-274',
      external_url: 'https://linear.app/x/CAI-274',
      synced_at: '2026-09-13 05:40:00', stage_live: false,
    }))
    await page.goto(workbenchPath(242))

    await expect(page.getByTestId('stage-ref')).toHaveText('CAI-274')
    await expect(page.getByTestId('stage-freshness')).toContainText('as of')
    await openMoreMenu(page)
    await expect(page.getByTestId('refresh-stage')).toBeVisible()
    await expect(page.getByTestId('refresh-stage')).toContainText('Refresh stage from CAI-274')
  })

test('a failed refresh is an inline note that says the stage is unchanged',
  async ({ page }) => {
    await stub(page, ledger({
      origin: 'linear', external_ref: 'CAI-274',
      synced_at: '2026-09-13 05:40:00', stage_live: false,
    }))
    await page.route(/\/features\/242\/refresh$/, (route) =>
      route.fulfill({ status: 502, json: { error: 'linear is unreachable' } }))
    await page.goto(workbenchPath(242))

    await openMoreMenu(page)
    await page.getByTestId('refresh-stage').click()

    const note = page.getByTestId('stage-refresh-failed')
    await expect(note).toBeVisible()
    await expect(note).toContainText('unchanged')
    await expect(note).toContainText('local')
    // Still there, still dated — nothing was persisted, so nothing moved.
    await expect(page.getByTestId('stage-freshness')).toContainText('as of')
  })

test('the session row short id links into the trace', async ({ page }) => {
  await stub(page, ledger())
  await page.goto(workbenchPath(242, 'feature-sessions'))

  const id = page.locator('.ev-id').first()
  await expect(id).toHaveText('abcdef01')
  await expect(id).toHaveAttribute('href', '/trace/sessions/abcdef0123456789')
})

test('a run-lane row offers no un-declare and names its task', async ({ page }) => {
  await stub(page, ledger({
    sessions: {
      rows: [{
        trace_id: 'abcdef0123456789', short_trace: 'abcdef01',
        date: '2026-09-01', title: 'ran from a task',
        cost_usd: 4.2, provenance: 'run', round: null, is_primary: true,
        task_id: 44,
      }],
      gaps: { traceless_runs: 0 },
    },
  }))
  await page.goto(workbenchPath(242, 'feature-sessions'))

  const tag = page.getByTestId('feature-sessions').locator('a.ledger-tag')
  await expect(tag).toHaveText('task #44')
  await expect(tag).toHaveAttribute('href', '/tasks/44')
  await expect(page.locator('.ev-undeclare')).toHaveCount(0)
})

test('the defects fact reads as a sentence, not a fraction', async ({ page }) => {
  await stub(page, ledger({ defects: { open: 0, total: 3, escapes: 0 } }))
  await page.goto('/features/242')

  const fact = page.getByTestId('fact-defects')
  await expect(fact).toHaveText('No open defects.')
  await expect(fact).not.toContainText('0 / 3')
  await expect(fact).not.toHaveClass(/is-alarm/)
})

test('a closed escape is history, not an alarm', async ({ page }) => {
  await stub(page, ledger({ defects: { open: 0, total: 3, escapes: 1 } }))
  await page.goto('/features/242')

  const fact = page.getByTestId('fact-defects')
  await expect(fact).toContainText('No open defects.')
  await expect(fact).toContainText('1 found after a ship, all-time (closed included).')
  await expect(fact).not.toHaveClass(/is-alarm/)
})

test('reporting a defect re-reads the counts above it', async ({ page }) => {
  let reported = false
  await page.route(/\/api\/features\/[^/?]+$/, (route) => route.fulfill({
    json: ledger({ defects: reported
      ? { open: 1, total: 3, escapes: 0 }
      : { open: 0, total: 2, escapes: 0 } }),
  }))
  await page.route(/\/api\/defects(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      reported = true
      return route.fulfill({ json: { ok: true, outcome: 'opened',
        defect: { id: 901, status: 'open', round: 1, symptom: 'it broke' } } })
    }
    return route.fulfill({ json: { items: [], pagination: { total: 0 } } })
  })
  await page.goto(workbenchPath(242))
  const count = page.getByTestId('wb-nav-defects')
  await expect(count).toContainText('0/2')

  await page.getByTestId('feature-report-defect').click()
  await page.getByTestId('new-defect-symptom').fill('it broke')
  await page.getByTestId('new-defect-submit').click()

  await expect(count).toContainText('1/3')
  await expect(page.getByTestId('wb-summary-defects')).toContainText('1 open of 3')
})

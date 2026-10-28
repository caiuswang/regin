/**
 * F185 S1 — the workbench defects section draws each row's verbs on the row,
 * exactly the ones its state allows (the spec's "缺陷行" table); destructive
 * ones ask first; a refusal is told on the row. Every route is mocked: a spec
 * that drives the real API mutates the operator's ledger.
 */
import { test, expect } from './auth-fixture.js'
import { workbenchPath } from './feature-page.js'

const FEATURE = 242

const LEDGER = {
  id: FEATURE, title: 'Feature workbench', origin: 'native',
  external_ref: null, external_url: null, sync_error: null, body: 'spec',
  stage: { stage: 'build', blurb: '', rounds: 1, claimed_at: null, open_defects: 2, escapes: 1 },
  synced_at: null, stage_live: true,
  cost: { usd: 0, sessions: 0, recalled: 0, shared: 0, gaps: {} },
  work_time: { active_work_ms: 0, gaps: {} },
  tokens: { input: 0, output: 0 },
  sessions: { rows: [], gaps: { traceless_runs: 0 } },
  defects: { open: 2, total: 4, escapes: 1 },
  coverage: { declared_sessions: 0, all_sessions: 0, declared_usd: 0, all_usd: 0 },
}

function defect(id, over = {}) {
  return {
    id, feature_id: FEATURE, feature_title: 'Feature workbench',
    symptom: `symptom ${id}`, status: 'open', round: 1,
    blamed_event_kind: 'started', missing_check: null, suspect_paths: [],
    fix_task_id: null, fix_state: null, fix_drift: false,
    triage_state: null, triage_reason: null, queue_position: null,
    images: [], opened_at: '2026-10-24 12:00:00',
    updated_at: '2026-10-24 12:00:00', closed_at: null, ...over,
  }
}

const OPEN = defect(63)
const LINKED = defect(66, { fix_task_id: 124, fix_state: 'running' })
const ESCAPED = defect(58, { status: 'closed', round: 2, blamed_event_kind: 'shipped',
                             missing_check: 'test_refresh_respects_reopen', closed_at: '2026-10-26 12:00:00' })
const DECLINED = defect(70, { status: 'closed', triage_state: 'declined',
                              queue_position: 'declined', triage_reason: 'works as designed' })

const page0 = items => ({ items, pagination: { total: items.length, page: 0, size: 200,
                                               has_next: false, has_prev: false } })

/** The workbench over `defects`; every write lands in the returned list. */
async function stub(page, defects = [OPEN, LINKED, ESCAPED, DECLINED]) {
  const writes = []
  await page.route(/\/api\/features\/\d+$/, route =>
    (route.request().method() === 'GET' ? route.fulfill({ json: LEDGER }) : route.fallback()))
  await page.route(/\/api\/features\?/, route => route.fulfill({ json: {
    items: [{ id: 81, title: 'The ledger', stage: 'building' }], pagination: { total: 1 } } }))
  await page.route('**/api/tasks?**', route => route.fulfill({ json: { ...page0([]), next_cursor: null } }))
  await page.route(/\/api\/defects\?/, route => route.fulfill({ json: page0(defects) }))
  await page.route(/\/api\/defects\/\d+\/[a-z-]+$/, async (route) => {
    const req = route.request()
    writes.push([req.method(), new URL(req.url()).pathname, req.postDataJSON()])
    await route.fulfill({ json: { defect: defects[0] } })
  })
  return writes
}

const confirmBox = page => page.locator('div.fixed.inset-0.z-50')
const verbs = (page, id) => page.getByTestId(`defect-verbs-${id}`).getByRole('button')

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

test('test_defect_row_verbs_follow_state', async ({ page }) => {
  await stub(page)
  await page.goto(workbenchPath(FEATURE))

  // On the row at rest — no expanding, no ⋯ menu — and exactly the table's set.
  await expect(verbs(page, 63)).toHaveText(
    ['Link to a task…', 'Merge into…', 'Decline…', 'Re-attribute', 'Attach image…'])
  await expect(verbs(page, 66)).toHaveText(
    ['Unlink task', 'Move to another task…', 'Merge into…', 'Decline…', 'Re-attribute', 'Attach image…'])
  await expect(verbs(page, 58)).toHaveText(['Reopen', 'Re-attribute', 'Attach image…'])
  // Declined is closed too, but reopening would bump the round it never had.
  await expect(verbs(page, 70)).toHaveText(['Restore', 'Re-attribute', 'Attach image…'])

  const card = page.getByTestId('feature-defects')
  await expect(card.locator('[data-testid^="defect-more-"]')).toHaveCount(0)
  // Snooze: an attributed defect has left the queue, so the server refuses it.
  await expect(card.locator('[data-testid^="defect-verb-snooze-"]')).toHaveCount(0)

  // Only open, unlinked rows can join one new fix task; the head carries the count.
  await expect(card.getByTestId('defect-select-63')).toBeVisible()
  await expect(card.locator('[data-testid^="defect-select-"]')).toHaveCount(1)
  await card.getByTestId('defect-select-63').click()
  await expect(page.getByTestId('feature-defects-batch-create')).toHaveText('Create one fix task (1)')
})

test('test_destructive_verbs_confirm', async ({ page }) => {
  const writes = await stub(page)
  await page.route(/\/api\/defects\?status=open/, route => route.fulfill({ json: page0([defect(17)]) }))
  await page.goto(workbenchPath(FEATURE))
  const row = id => page.getByTestId(`defect-row-${id}`)

  const cancelThen = async () => {
    await expect(confirmBox(page)).toBeVisible()
    await confirmBox(page).getByRole('button', { name: 'Cancel' }).click()
    await expect(confirmBox(page)).toHaveCount(0)
  }

  await row(63).getByTestId('defect-verb-merge-63').click()
  await row(63).getByTestId('merge-option-17').click()
  await row(63).getByTestId('merge-confirm').click()
  await cancelThen()

  await row(63).getByTestId('defect-verb-decline-63').click()
  await row(63).getByTestId('defect-decline-field-63').fill('not a bug')
  await row(63).getByTestId('defect-decline-submit-63').click()
  await cancelThen()

  await row(58).getByTestId('defect-verb-reopen-58').click()
  await cancelThen()

  await row(66).getByTestId('defect-verb-attribute-66').click()
  await row(66).getByTestId('defect-attribute-picker-66').click()
  await row(66).getByTestId('defect-attribute-picker-66-option-81').click()
  await row(66).getByTestId('defect-attribute-submit-66').click()
  await cancelThen()

  expect(writes).toEqual([])

  // Accepting sends exactly the request the question named.
  await row(66).getByTestId('defect-attribute-submit-66').click()
  await confirmBox(page).getByRole('button').last().click()
  await expect.poll(() => writes).toEqual([['POST', '/api/defects/66/attribute', { feature_id: 81 }]])
})

test('test_row_failure_shown_inline', async ({ page }) => {
  await stub(page)
  await page.route('**/api/defects/63/fix-item', route => route.fulfill({
    status: 409, json: { error: 'no task 999' } }))
  await page.goto(workbenchPath(FEATURE))

  const row = page.getByTestId('defect-row-63')
  await row.getByTestId('defect-verb-fix_link-63').click()
  await row.getByTestId('defect-fix-item-field-63').fill('999')
  await row.getByTestId('defect-fix-item-submit-63').click()

  await expect(row.getByTestId('defect-refusal-63')).toContainText('no task 999')
  await expect(page.getByTestId('defect-row-66').getByTestId('defect-refusal-66')).toHaveCount(0)
  await expect(page.locator('.toast')).toHaveCount(0)
  await expect(page.getByTestId('feature-defect-result')).toHaveCount(0)
})

test('test_viewer_sees_no_row_verbs', async ({ page }) => {
  await asViewer(page)
  await stub(page)
  await page.goto(workbenchPath(FEATURE))

  const card = page.getByTestId('feature-defects')
  await expect(card.getByTestId('defect-row-63')).toBeVisible()
  await expect(card.locator('[data-testid^="defect-verbs-"]')).toHaveCount(0)
  await expect(card.locator('[data-testid^="defect-select-"]')).toHaveCount(0)
  await expect(card.locator('[data-testid^="defect-more-"]')).toHaveCount(0)
  await expect(card.getByRole('checkbox')).toHaveCount(0)
})

test('a re-read that moves a row to another state closes its open form', async ({ page }) => {
  const state = { defects: [OPEN, LINKED] }
  await stub(page, state.defects)
  await page.route(/\/api\/defects\?/, route => route.fulfill({ json: page0(state.defects) }))
  await page.route('**/api/defects/66/fix-item', async (route) => {
    // Meanwhile another session closed #63.
    state.defects = [{ ...OPEN, status: 'closed', missing_check: 'test_x' }, { ...LINKED, fix_task_id: null }]
    await route.fulfill({ json: { defect: state.defects[1] } })
  })
  await page.goto(workbenchPath(FEATURE))

  const row = page.getByTestId('defect-row-63')
  await row.getByTestId('defect-verb-decline-63').click()
  await expect(row.getByTestId('defect-decline-field-63')).toBeVisible()

  await page.getByTestId('defect-verb-fix_clear-66').click()
  await expect(verbs(page, 63)).toHaveText(['Reopen', 'Re-attribute', 'Attach image…'])
  await expect(row.getByTestId('defect-decline-field-63')).toHaveCount(0)
})

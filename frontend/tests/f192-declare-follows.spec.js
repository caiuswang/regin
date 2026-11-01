/**
 * Feature #192 R7 — the declare dialog carries a "Follows" picker: searched
 * from the feature index, single-select, prefilled when the dialog opens as a
 * follow-up, clearable, and absent in adopt mode.
 *
 * Stubbed: every assertion is about what the dialog renders and what it
 * sends. The server half (the follows link written in the create's own
 * transaction) is pinned in tests/features/.
 */
import { test, expect } from './auth-fixture.js'

const EARLIER = { id: 242, title: 'Earlier phase', project_id: null, stage: 'building' }

function ledger(over = {}) {
  return {
    id: 242, title: 'Earlier phase', origin: 'native', external_ref: null,
    external_url: null, sync_error: null, body: '',
    project_id: null, project_name: null,
    stage: { stage: 'building', blurb: 'being built', rounds: 1,
             claimed_at: null, open_defects: 0, escapes: 0 },
    synced_at: null, stage_live: true, tokens: {},
    cost: { usd: null, upper_bound: false, sessions: 0, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: null, gaps: {} },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0 },
    coverage: { declared_sessions: 0, all_sessions: 0 },
    links: { follows: [], followed_by: [], related: [] },
    ...over,
  }
}

function index(items) {
  return {
    items, total: items.length,
    pagination: { strategy: 'offset', total: items.length, page: 0, size: 50,
                  has_next: false, has_prev: false },
    coverage: { declared_sessions: 0, all_sessions: 0, declared_usd: 0, all_usd: 0 },
    unattributed_defects: 0,
  }
}

async function stub(page) {
  const sent = { posts: [], searches: [] }
  await page.route(/\/api\/features(\?.*)?$/, (route) => {
    const req = route.request()
    if (req.method() === 'POST') {
      sent.posts.push(req.postDataJSON())
      return route.fulfill({ status: 201, json: ledger({ id: 243, title: 'next' }) })
    }
    const params = new URL(req.url()).searchParams
    const q = params.get('q') || ''
    if (q) sent.searches.push({ q, size: params.get('size') })
    const hit = q && EARLIER.title.toLowerCase().includes(q.toLowerCase())
    return route.fulfill({ json: index(hit ? [EARLIER] : []) })
  })
  await page.route(/\/api\/features\/242(\?.*)?$/, (route) =>
    route.request().method() === 'GET'
      ? route.fulfill({ json: ledger() }) : route.fallback())
  return sent
}

async function openFromIndex(page) {
  await page.goto('/features')
  await page.getByTestId('declare-feature').click()
  const dialog = page.getByTestId('new-feature')
  await expect(dialog).toBeVisible()
  return dialog
}

test.use({ viewport: { width: 1280, height: 900 } })

test('test_declare_with_follows_picker', async ({ page }) => {
  const sent = await stub(page)
  const dialog = await openFromIndex(page)

  const picker = dialog.getByTestId('declare-follows-picker')
  await expect(picker).toHaveValue('')
  await dialog.getByTestId('declare-title').fill('next')
  await picker.fill('earlier')
  await expect.poll(() => sent.searches.at(-1)).toEqual({ q: 'earlier', size: '8' })
  // The mouse path, not Enter: a label-wrapped picker undoes a clicked pick.
  await dialog.getByTestId('declare-follows-picker-option-242').click()
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toContainText('#242 Earlier phase')

  await dialog.getByTestId('declare-submit').click()
  await expect.poll(() => sent.posts.length).toBe(1)
  expect(sent.posts[0]).toMatchObject({ title: 'next', follows: 242 })
})

test('test_declare_without_follows_sends_none', async ({ page }) => {
  const sent = await stub(page)
  const dialog = await openFromIndex(page)
  await dialog.getByTestId('declare-title').fill('standalone')
  await dialog.getByTestId('declare-submit').click()
  await expect.poll(() => sent.posts.length).toBe(1)
  expect(sent.posts[0]).not.toHaveProperty('follows')
})

test('test_declare_follows_kept_across_close', async ({ page }) => {
  await stub(page)
  const dialog = await openFromIndex(page)
  await dialog.getByTestId('declare-title').fill('draft')
  await dialog.getByTestId('declare-follows-picker').fill('earlier')
  await dialog.getByTestId('declare-follows-picker-option-242').click()
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()

  await page.getByTestId('declare-feature').click()
  await expect(dialog.getByTestId('declare-title')).toHaveValue('draft')
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toContainText('#242')

  await dialog.getByTestId('declare-discard').click()
  await page.getByTestId('declare-feature').click()
  await expect(dialog.getByTestId('declare-follows-picker')).toHaveValue('')
})

test('test_adopt_mode_has_no_follows_picker', async ({ page }) => {
  await stub(page)
  const dialog = await openFromIndex(page)
  await expect(dialog.getByTestId('declare-follows')).toBeVisible()
  await dialog.getByTestId('mode-adopt').click()
  await expect(dialog.getByTestId('declare-follows')).toHaveCount(0)
})

test('test_declare_follows_refused_shows_server_msg', async ({ page }) => {
  await stub(page)
  await page.route(/\/api\/features$/, (route) => route.request().method() === 'POST'
    ? route.fulfill({ status: 400, json: { ok: false, msg: 'no feature #242' } })
    : route.fallback())
  const dialog = await openFromIndex(page)
  await dialog.getByTestId('declare-title').fill('next')
  await dialog.getByTestId('declare-follows-picker').fill('earlier')
  await dialog.getByTestId('declare-follows-picker-option-242').click()
  await dialog.getByTestId('declare-submit').click()
  await expect(dialog.getByRole('alert')).toContainText('no feature #242')
})

test('test_declare_follows_prefilled_and_clearable', async ({ page }) => {
  const sent = await stub(page)
  await page.goto('/features/242')
  await page.getByTestId('overview-new-follow-up').click()
  const dialog = page.getByTestId('new-feature')
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toContainText('#242 Earlier phase')

  await dialog.getByTestId('declare-follows-picker-clear').click()
  await expect(dialog.getByTestId('declare-follows-picker')).toHaveValue('')
  await dialog.getByTestId('declare-title').fill('next')
  await dialog.getByTestId('declare-submit').click()

  await expect.poll(() => sent.posts.length).toBe(1)
  expect(sent.posts[0]).not.toHaveProperty('follows')
})

test('test_follow_up_prefill_not_carried_into_plain_declare', async ({ page }) => {
  await stub(page)
  await page.goto('/features/242')
  await page.getByTestId('overview-new-follow-up').click()
  const dialog = page.getByTestId('new-feature')
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toContainText('#242')
  await page.keyboard.press('Escape')
  await expect(dialog).toBeHidden()

  await page.goto('/features')
  await page.getByTestId('declare-feature').click()
  await expect(dialog.getByTestId('declare-follows-picker')).toHaveValue('')
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toHaveCount(0)
})

test('test_follow_up_prefill_replaceable', async ({ page }) => {
  const sent = await stub(page)
  await page.route(/\/api\/features\?.*q=/, (route) => route.fulfill({
    json: index([{ id: 300, title: 'Other phase', project_id: null, stage: 'spec' }]),
  }))
  await page.goto('/features/242')
  await page.getByTestId('overview-new-follow-up').click()
  const dialog = page.getByTestId('new-feature')
  await dialog.getByTestId('declare-follows-picker-clear').click()
  await dialog.getByTestId('declare-follows-picker').fill('other')
  await dialog.getByTestId('declare-follows-picker-option-300').click()
  await expect(dialog.getByTestId('declare-follows-picker-chosen')).toContainText('#300 Other phase')
  await dialog.getByTestId('declare-title').fill('next')
  await dialog.getByTestId('declare-submit').click()
  await expect.poll(() => sent.posts.length).toBe(1)
  expect(sent.posts[0]).toMatchObject({ follows: 300 })
})

test('test_declare_follows_list_closes_on_outside_click', async ({ page }) => {
  const sent = await stub(page)
  const dialog = await openFromIndex(page)
  const list = dialog.getByTestId('declare-follows-picker-list')

  await dialog.getByTestId('declare-follows-picker').click()
  await expect(list).toBeVisible()
  await dialog.getByTestId('declare-title').click()
  await expect(list).toHaveCount(0)

  await dialog.getByTestId('declare-follows-picker').click()
  await expect(list).toBeVisible()
  await page.keyboard.press('Tab')
  await expect(list).toHaveCount(0)

  await dialog.getByTestId('declare-title').fill('standalone')
  await dialog.getByTestId('declare-submit').click()
  await expect.poll(() => sent.posts.length).toBe(1)
  expect(sent.posts[0]).not.toHaveProperty('follows')
})

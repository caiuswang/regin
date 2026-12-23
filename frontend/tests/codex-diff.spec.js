import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

const errors = new WeakMap()
test.beforeEach(({ page }) => {
  errors.set(page, [])
  page.on('pageerror', error => errors.get(page).push(error.message))
  page.on('console', msg => {
    if (msg.type() === 'error') errors.get(page).push(msg.text())
  })
})
test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
  expect(errors.get(page)).toEqual([])
})

async function seed(page, { ended = false, agent = 'codex', commands = [] } = {}) {
  const id = randomUUID()
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const start = new Date().toISOString()
  const res = await page.request.post('/api/session-spans', {
    headers: { Authorization: 'Bearer ' + token },
    data: Array.from({ length: ended ? 40 : 2 }, (_, i) => ({
      name: i % 2 ? 'assistant_response' : 'prompt', trace_id: id, span_id: id + i,
      parent_id: i % 2 ? id + (i - 1) : null,
      start_time: new Date(Date.parse(start) + i).toISOString(), attributes: { agent_type: agent, text: 'sample ' + i, is_test: true },
    })),
  })
  expect(res.ok()).toBeTruthy()
  await page.route('**/bridge-commands', route => route.fulfill({ json: { commands } }))
  await page.route('**/sessions/' + id + '/map*', async route => {
    const response = await route.fetch()
    await route.fulfill({ response, json: {
      ...await response.json(), ended_at: ended ? start : null, sdk_owned: !ended,
      bridge_reachable: !ended, phase: 'idle', agent_phase: { main: 'idle' },
    } })
  })
  await page.goto('/trace/sessions/' + id + '?view=conversation')
  await expect(page.locator('.event-spine-row').first()).toBeVisible()
  return id
}

const row = id => ({ id, path: id + '.js', op: 'modify' })
const list = (scope = 'workspace') => ({
  scope, partial: false, entries: scope === 'workspace'
    ? [{ ...row('other'), op: 'untracked' }, row('second')]
    : [{ ...row('old'), op: 'move', to: 'committed.js', event: { turn_id: 'turn42' } }],
})
const body = (scope, id) => ({
  scope, id, state: 'text', added: 1, removed: 0, diff: '@@ -0,0 +1 @@\n+' + id + 'x'.repeat(500),
})
const changes = '**/sessions/*/changes?*'
function respond(route) {
  const query = new URL(route.request().url()).searchParams
  const scope = query.get('scope')
  const id = query.get('id')
  return route.fulfill({ json: id ? body(scope, id) : list(scope) })
}

for (const embedded of [false, true]) {
  test('test_codex_diff_local_command ' + (embedded ? 'embedded' : 'ordinary'), async ({ page }) => {
    const sent = []
    await page.route('**/bridge-send', route => {
      sent.push(route.request().postDataJSON().text)
      return route.fulfill({ json: { delivered: false, detail: 'fixture' } })
    })
    await page.route(changes, respond)
    await seed(page, { commands: embedded ? [{ name: 'diff' }] : [] })
    if (embedded) {
      await page.locator('.event-spine-row').filter({ hasText: 'sample 1' }).first().locator('.present-open').click()
      await page.getByTestId('present-reply').click()
    } else await page.getByTestId('followup-pill').click()
    const input = page.getByTestId('followup-textarea').filter({ visible: true })
    await input.fill('/dif')
    const options = page.getByTestId('live-command-item')
    await expect(options).toHaveCount(1)
    await options.click()
    await expect(input).toHaveValue('/diff ')
    await expect(page.getByTestId('diff-panel')).toHaveCount(0)
    if (embedded) await input.press('Control+Enter')
    else await page.getByTestId('followup-send').click()
    await expect(page.locator('.diff-block')).toContainText('other')
    await page.keyboard.press('Escape')
    await expect(input).toHaveValue('')
    expect(sent).toEqual([])
    await input.fill('see /diff')
    await input.press('Control+Enter')
    await expect.poll(() => sent).toEqual(['see /diff'])
    await input.fill('/diff arg')
    await input.press('Control+Enter')
    await expect.poll(() => sent).toEqual(['see /diff', '/diff arg'])
  })
}

test('test_codex_diff_review_panel 深色主题下差异正文使用代码底色', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('regin_theme', 'dark'))
  await page.route(changes, respond)
  await seed(page)
  await page.getByTestId('review-changes').click()
  const code = page.getByTestId('diff-panel').locator('.diff-block')
  await expect(code).toHaveCSS('background-color', 'rgb(13, 17, 23)')
})

for (const width of [1280, 390]) {
  test('test_codex_diff_review_panel ' + width, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 })
    await page.route(changes, respond)
    await seed(page, { ended: true })
    const button = page.getByTestId('review-changes')
    const panel = page.getByTestId('diff-panel')
    const scroll = () => page.evaluate(() =>
      (document.querySelector('[data-trace-scroller]') || document.querySelector('.content-scroll')).scrollTop)
    await button.scrollIntoViewIfNeeded()
    if (width === 1280) {
      await page.getByTestId('header-details-toggle').click()
      await expect(page.getByTestId('trace-header-digest')).toBeVisible()
      await page.evaluate(() => document.fonts.ready)
      await page.getByTestId('trace-sticky-header').evaluate(el => Promise.all(el.getAnimations().map(a => a.finished)))
      await page.locator('[data-trace-scroller]').evaluate(el => { el.scrollTop = 120 })
      await expect.poll(scroll).toBe(120)
    }
    await button.evaluate(el => el.addEventListener('click', () => {
      const reader = document.querySelector('[data-trace-scroller]') || document.querySelector('.content-scroll')
      el.dataset.beforeOpen = reader.scrollTop
    }, { capture: true, once: true }))
    await button.click()
    const top = Number(await button.getAttribute('data-before-open'))
    if (width === 1280) expect(top).toBeGreaterThan(0)
    await expect(panel).toContainText('HEAD')
    await expect(panel).toContainText('Files · 2')
    const code = panel.locator('.diff-block')
    await expect(code).toContainText('other')
    expect(await code.evaluate(el => el.scrollWidth > el.clientWidth)).toBeTruthy()
    expect(await panel.evaluate(el => el.scrollWidth <= el.clientWidth)).toBeTruthy()
    if (width === 390) await page.getByTestId('diff-back').click()
    await page.getByTestId('diff-entry').last().click()
    await expect(code).toContainText('second')
    await page.getByTestId('diff-refresh').click()
    await expect(code).toContainText('second')
    await page.getByTestId('diff-session').click()
    await expect(code).toContainText('old')
    await expect(panel).toContainText('old.js → committed.js')
    await expect(panel).toContainText('turn42')
    await expect(panel).toContainText('File patches · 1')
    await expect(panel).not.toContainText('other.js')
    await page.keyboard.press('Escape')
    await expect(panel).toHaveCount(0)
    expect(await scroll()).toBe(top)
  })
}

test('test_codex_diff_request_identity', async ({ page }) => {
  const pending = []
  await page.route(changes, route => { pending.push(route) })
  const take = async () => {
    await expect.poll(() => pending.length).toBeGreaterThan(0)
    return pending.shift()
  }
  await seed(page)
  const panel = page.getByTestId('diff-panel')
  const refresh = page.getByTestId('diff-refresh')
  await page.getByTestId('review-changes').click()
  const stale = await take()
  await expect(panel).toContainText('Loading')
  await refresh.click()
  await (await take()).fulfill({ json: { reason: 'not_git' } })
  await expect(panel).toContainText('Not a Git')
  await page.getByTestId('diff-session').click()
  await respond(await take())
  const history = await take()
  await page.getByTestId('diff-workspace').click()
  await respond(await take())
  const first = await take()
  await page.getByTestId('diff-entry').last().click()
  await respond(await take())
  await respond(first)
  await respond(history)
  await stale.fulfill({ json: { ...list(), entries: [] } })
  await expect(panel.locator('.diff-block')).toContainText('second')
  await refresh.click()
  await (await take()).fulfill({ json: { reason: 'unreadable' } })
  await expect(panel).toContainText('Try again')
  await refresh.click()
  await (await take()).fulfill({ json: { ...list(), entries: [] } })
  await expect(panel).toContainText('No workspace changes')
})

test('test_codex_diff_local_command attachments and draft', async ({ page }) => {
  await page.route(changes, respond)
  await seed(page)
  await page.route('**/bridge-attachments', route => route.fulfill({ json: { idx: 1, marker: '[Image #1]' } }))
  await page.getByTestId('followup-pill').click()
  const input = page.getByTestId('followup-textarea')
  await page.getByTestId('followup-file').setInputFiles({
    name: 'test.png', mimeType: 'image/png',
    buffer: Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAIAAAAECAIAAAArjXluAAAAEElEQVR42mM4oaEBRAzYKAB/nAjB1BwJlwAAAABJRU5ErkJggg==', 'base64'),
  })
  await expect(input).toHaveValue('[Image #1] ')
  await input.fill('/diff')
  await page.getByTestId('review-changes').click()
  await expect(page.getByTestId('diff-panel')).toBeVisible()
  await page.keyboard.press('Escape')
  await expect(input).toHaveValue('/diff')
  await expect(page.getByTestId('followup-attachments').locator('img')).toHaveCount(1)
  await assertForwarded(page, input)
})

async function assertForwarded(page, input) {
  await page.route('**/bridge-send', route => route.fulfill({ json: { delivered: true } }))
  const sent = page.waitForRequest('**/bridge-send')
  await input.press('Control+Enter')
  expect((await sent).postDataJSON().text).toBe('/diff')
  await expect(page.getByTestId('diff-panel')).toHaveCount(0)
}

test('test_codex_diff_local_command other provider', async ({ page }) => {
  await seed(page, { agent: 'claude' })
  await expect(page.getByTestId('review-changes')).toHaveCount(0)
  await page.getByTestId('followup-pill').click()
  const input = page.getByTestId('followup-textarea')
  await input.fill('/diff')
  await assertForwarded(page, input)
})

test('test_codex_diff_request_identity session switch', async ({ page }) => {
  const b = await seed(page)
  const a = await seed(page)
  await page.route(changes, respond)
  const stale = Promise.withResolvers()
  await page.route('**/sessions/' + a + '/changes?*', route => { stale.resolve(route) })
  await page.getByTestId('review-changes').click()
  const request = await stale.promise
  await page.evaluate(id => document.querySelector('#app').__vue_app__.config.globalProperties.$router
    .push('/trace/sessions/' + id + '?view=conversation'), b)
  await expect(page.getByTestId('diff-panel')).toHaveCount(0)
  await page.getByTestId('review-changes').click()
  await expect(page.locator('.diff-block')).toContainText('other')
  await request.fulfill({ json: { reason: 'no_cwd' } })
  await expect(page.locator('.diff-block')).toContainText('other')
})

test('test_codex_diff_review_panel partial and file states', async ({ page }) => {
  const states = ['binary', 'too_large', 'missing', 'move_only', 'text']
  await page.route(changes, route => {
    const query = new URL(route.request().url()).searchParams
    const id = query.get('id')
    const scope = query.get('scope')
    return route.fulfill({ json: id
      ? { scope, id, state: id, ...(id === 'text' ? { diff: '', added: 0, removed: 0 } : {}) }
      : { scope, partial: true, entries: scope === 'workspace' ? [] : states.map(row) } })
  })
  await seed(page)
  await page.getByTestId('review-changes').click()
  const panel = page.getByTestId('diff-panel')
  await expect(panel).toContainText('Incomplete record')
  await expect(panel).not.toContainText('No workspace changes')
  await page.getByTestId('diff-session').click()
  await expect(panel).toContainText('Incomplete record')
  const labels = ['Binary file', 'Diff exceeds', 'Missing or unreadable', 'Moved without edits', '+0 / −0']
  for (const [index, label] of labels.entries()) {
    await page.getByTestId('diff-entry').nth(index).click()
    await expect(panel).toContainText(label)
  }
})

test('test_codex_diff_local_command selected skill', async ({ page }) => {
  await seed(page)
  await page.route('**/bridge-skills', route => route.fulfill({ json: {
    skills: [{ name: 'review', id: 'review-id', source: 'project' }],
  } }))
  await page.getByTestId('followup-pill').click()
  const input = page.getByTestId('followup-textarea')
  await input.fill('/dif')
  await page.getByTestId('live-command-item').click()
  await expect(input).toHaveValue('/diff ')
  await input.pressSequentially('$rev')
  await expect(page.getByRole('listbox', { name: '$ skill', exact: true }).getByRole('option')).toContainText('review')
  await input.press('Tab')
  await page.route('**/bridge-send', route => route.fulfill({ json: { delivered: true } }))
  const sent = page.waitForRequest('**/bridge-send')
  await page.getByTestId('followup-send').click()
  expect((await sent).postDataJSON()).toMatchObject({ text: '/diff $review', skill: { id: 'review-id' } })
  await expect(page.getByTestId('diff-panel')).toHaveCount(0)
})

test('test_codex_diff_request_identity detail errors', async ({ page }) => {
  await seed(page)
  await page.route(changes, respond)
  await page.evaluate(() => {
    const original = window.fetch
    let attempts = 0
    window.fetch = async (url, options) => {
      if (String(url).includes('/changes?') && String(url).includes('&id=')) {
        if (++attempts === 1) throw new TypeError('offline')
        if (attempts === 2) return Response.json({ error: 'refresh_required' }, { status: 404 })
      }
      return original(url, options)
    }
  })
  await page.getByTestId('review-changes').click()
  const panel = page.getByTestId('diff-panel')
  await expect(panel).toContainText('Try again')
  await page.getByTestId('diff-entry').last().click()
  await expect(panel).toContainText('Entry expired')
  await expect(page.getByTestId('diff-entry')).toHaveCount(2)
  await page.getByTestId('diff-refresh').click()
  await expect(panel.locator('.diff-block')).toContainText('second')
})

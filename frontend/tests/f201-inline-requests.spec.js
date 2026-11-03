/**
 * Answering a parked agent from its own session detail page (F201 S4): the
 * request renders inline — details collapsed, any reader mode — and delivers
 * through the same `bridge-answer` / `bridge-decide` calls the banner pop-out
 * uses, retiring only on a delivered answer or an authoritative resolve.
 *
 * The blocker feed is stubbed: an E2E run cannot park a real agent, and which
 * card is answerable is pinned server-side (`tests/web/test_blocker_assembly.py`).
 * The stub is stateful so a route-entry re-read never re-installs a request
 * that was already answered.
 */
import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

const at = i => `2026-05-08T12:00:${String(i).padStart(2, '0')}`

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

async function seed(page) {
  const traceId = randomUUID()
  if (!page.url().includes('/trace/')) await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  expect((await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` },
    data: [
      { trace_id: traceId, span_id: `p-${traceId}`, parent_id: null, name: 'prompt',
        start_time: at(0), attributes: { text: 'parked here', is_test: true } },
      { trace_id: traceId, span_id: `a-${traceId}`, parent_id: `p-${traceId}`,
        name: 'assistant_response', start_time: at(1), duration_ms: 500,
        attributes: { text: 'asking', is_test: true } },
    ],
  })).ok()).toBeTruthy()
  return traceId
}

const opt = (index, label) => ({ index, label, description: '', preview: '' })

function card(traceId, fields) {
  return {
    id: Math.floor(Math.random() * 1e6) + 900000, version: 1, trace_id: traceId,
    msg_key: 'permission-pending', msg_type: 'blocker', title: 'Question', body: '',
    session_title: 'inline', created_at: new Date().toISOString(),
    span_id: `toolu-${traceId.slice(0, 8)}`, header: '', alias_trace_ids: [],
    dismissed: false, bridge_reachable: true, sdk_owned: false,
    tool_name: '', requested_permission: '',
    ...fields,
  }
}

function questionCard(traceId, questions, extra = {}) {
  return card(traceId, {
    kind: 'question', answerable: 'question',
    question: questions[0].question, header: questions[0].header,
    options: questions[0].options,
    multi_select: questions.some(q => q.multiSelect), questions, ...extra,
  })
}

// `cards` is mutated by the caller (or by a delivered answer) to model server
// truth; every /blockers read reflects it.
async function stubFeed(page, cards, { answer = () => ({ delivered: true }) } = {}) {
  const sent = []
  await page.route('**/api/agent-messages/blockers', route => route.fulfill({
    json: {
      blockers: cards.filter(c => !c.dismissed),
      silenced: cards.filter(c => c.dismissed),
      parked: cards.map(c => ({ trace_id: c.trace_id, since: c.created_at })),
    },
  }))
  for (const path of ['bridge-answer', 'bridge-decide']) {
    await page.route(`**/api/sessions/*/${path}`, async (route) => {
      const traceId = route.request().url().split('/api/sessions/')[1].split('/')[0]
      const body = route.request().postDataJSON()
      sent.push({ path, traceId, body })
      const res = answer(sent.length, { path, traceId, body })
      if (res.delivered) {
        const i = cards.findIndex(c => c.trace_id === traceId)
        if (i >= 0) cards.splice(i, 1)
      }
      await route.fulfill({ json: res })
    })
  }
  return sent
}

// In-app navigation, not `page.goto`: a reload drops every in-memory draft,
// and moving between sessions inside the SPA is the path the operator takes.
async function spaGo(page, path) {
  await page.evaluate(to => document.querySelector('#app')
    .__vue_app__.config.globalProperties.$router.push(to), path)
}

async function openCollapsed(page, traceId, view = 'conversation', { spa = false } = {}) {
  const path = `/trace/sessions/${traceId}?view=${view}`
  if (spa) await spaGo(page, path)
  else await page.goto(path)
  await expect(page).toHaveURL(new RegExp(traceId))
  const toggle = page.getByTestId('header-details-toggle')
  await expect(toggle).toBeVisible({ timeout: 10_000 })
  if (await toggle.getAttribute('aria-expanded') === 'true') await toggle.click()
  await expect(toggle).toHaveAttribute('aria-expanded', 'false')
}

const inline = page => page.getByTestId('inline-request')

test('test_inline_questions_cover_complete_request', async ({ page }) => {
  const traceId = await seed(page)
  const cards = [questionCard(traceId, [
    { question: 'Which corpus?', header: 'Corpus', multiSelect: false,
      options: [opt(0, 'Repo'), opt(1, 'Folder')] },
    { question: 'Which checks?', header: 'Checks', multiSelect: true,
      options: [opt(0, 'Lint'), opt(1, 'Types'), opt(2, 'Tests')] },
    { question: 'Anything else?', header: 'Notes', multiSelect: false,
      options: [opt(0, 'No'), opt(1, 'Later')] },
  ])]
  const sent = await stubFeed(page, cards)
  await openCollapsed(page, traceId)

  const form = inline(page)
  await expect(form).toBeVisible()
  const submit = form.getByTestId('inline-request-submit')
  await expect(submit).toHaveText('Submit 3 answers')
  await expect(submit).toBeDisabled()

  await form.getByRole('radio', { name: /Folder/ }).click()
  await expect(submit).toBeDisabled()
  await form.getByTestId('blocker-next').click()
  await expect(form.getByText('Which checks?')).toBeVisible()
  await form.getByRole('checkbox', { name: /Tests/ }).click()
  await form.getByRole('checkbox', { name: /Lint/ }).click()
  await form.getByTestId('blocker-next').click()
  await expect(form.getByText('Anything else?')).toBeVisible()
  await form.getByTestId('blocker-stage-free').click()
  await expect(submit).toBeDisabled()
  await form.getByTestId('blocker-free-input').fill('  ship it  ')
  await expect(submit).toBeEnabled()
  await submit.click()

  await expect.poll(() => sent.length).toBe(1)
  expect(sent[0]).toEqual({
    path: 'bridge-answer', traceId,
    body: { answers: [
      { option_index: 1, label: 'Folder', confirm_text: 'Which corpus?' },
      { option_index: [0, 2], option_count: 3, label: 'Lint, Tests', confirm_text: 'Which checks?' },
      { option_index: 2, text: 'ship it', confirm_text: 'Anything else?' },
    ] },
  })
  await expect(page.getByTestId('inline-requests')).toHaveCount(0)
  expect(new URL(page.url()).pathname).toBe(`/trace/sessions/${traceId}`)
  await expect(page.getByRole('dialog')).toHaveCount(0)
})

test('test_inline_decisions_require_confirmation', async ({ page }) => {
  const traceId = await seed(page)
  const cards = [
    card(traceId, {
      kind: 'tool', answerable: 'decision', sdk_owned: true, title: 'Permission',
      question: 'Allow this command?', tool_name: 'Bash',
      requested_permission: 'rm -rf build', options: [],
    }),
    card(traceId, {
      msg_key: 'plan-pending', kind: 'plan', answerable: 'decision', sdk_owned: true,
      title: 'Plan', question: 'Approve the plan?', options: [],
      span_id: 'toolu-plan',
    }),
  ]
  const sent = await stubFeed(page, cards)
  await openCollapsed(page, traceId, 'timeline')

  const permission = inline(page).filter({ hasText: 'Allow this command?' })
  await expect(permission.getByTestId('inline-request-action')).toContainText('Bash · rm -rf build')

  await permission.getByRole('button', { name: 'Allow', exact: true }).click()
  await expect(permission).toContainText('Allow — sure?')
  await permission.getByRole('button', { name: 'Cancel' }).click()
  await permission.getByRole('button', { name: 'Deny', exact: true }).focus()
  await page.keyboard.press('Enter')
  await expect(permission).toContainText('Deny — sure?')
  expect(sent).toEqual([])
  await permission.getByRole('button', { name: 'Confirm' }).click()
  await expect.poll(() => sent.length).toBe(1)
  expect(sent[0]).toMatchObject({
    path: 'bridge-decide', traceId,
    body: { behavior: 'deny', tool_use_id: `toolu-${traceId.slice(0, 8)}` },
  })

  const plan = inline(page).filter({ hasText: 'Approve the plan?' })
  await plan.getByRole('button', { name: 'Approve plan' }).click()
  await expect(plan).toContainText('Approve plan — sure?')
  expect(sent).toHaveLength(1)
  await plan.getByRole('button', { name: 'Confirm' }).click()
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).toMatchObject({
    path: 'bridge-decide', body: { behavior: 'allow', tool_use_id: 'toolu-plan' },
  })
  await expect(page.getByTestId('inline-requests')).toHaveCount(0)
})

test('test_inline_request_failure_and_cross_surface_resolution', async ({ page }) => {
  const first = await seed(page)
  const second = await seed(page)
  const ask = traceId => questionCard(traceId, [
    { question: `Proceed with ${traceId.slice(0, 4)}?`, header: '', multiSelect: false,
      options: [opt(0, 'Yes'), opt(1, 'No')] },
  ])
  const cards = [ask(first), ask(second)]
  const sent = await stubFeed(page, cards, {
    answer: n => (n === 1 ? { delivered: false, detail: 'pane gone' } : { delivered: true }),
  })

  await openCollapsed(page, first)
  let form = inline(page)
  await form.getByTestId('blocker-stage-free').click()
  await form.getByTestId('blocker-free-input').fill('only for the first')

  // Another session's request never sees this draft.
  await openCollapsed(page, second, 'conversation', { spa: true })
  form = inline(page)
  await expect(form).toContainText(`Proceed with ${second.slice(0, 4)}?`)
  await expect(form.getByTestId('blocker-free-input')).toHaveCount(0)
  await expect(form.getByTestId('inline-request-submit')).toBeDisabled()

  // ...and coming back finds it under its own request identity.
  await openCollapsed(page, first, 'conversation', { spa: true })
  form = inline(page)
  await expect(form.getByTestId('blocker-free-input')).toHaveValue('only for the first')

  await form.getByTestId('inline-request-submit').click()
  await expect(form.getByTestId('inline-request-error')).toContainText('pane gone')
  await expect(form.getByTestId('blocker-free-input')).toHaveValue('only for the first')
  await expect(form.getByTestId('blocker-free-input')).toBeEditable()
  await expect(form.getByTestId('inline-request-submit')).toBeEnabled()
  expect(sent).toHaveLength(1)

  // Another surface — the banner's pop-out — answers the same request.
  await page.locator('.blocker-banner').getByRole('button', { name: /^Answer/ }).click()
  const popout = page.getByRole('dialog')
  await expect(popout).toContainText(`Proceed with ${first.slice(0, 4)}?`)
  await popout.getByRole('radio', { name: /Yes/ }).click()
  await popout.getByRole('button', { name: /Send/ }).click()
  await expect.poll(() => sent.length).toBe(2)
  expect(sent[1]).toMatchObject({ traceId: first, body: { option_index: 0, label: 'Yes' } })

  await expect(page.getByTestId('inline-requests')).toHaveCount(0)
  expect(sent).toHaveLength(2)
  // The pop-out pages on to the other session's request; leave it be.
  await expect(popout).toContainText(`Proceed with ${second.slice(0, 4)}?`)
  await page.keyboard.press('Escape')
  await expect(popout).toHaveCount(0)

  // The other session's request is untouched and still carries no draft.
  await openCollapsed(page, second, 'conversation', { spa: true })
  await expect(inline(page).getByTestId('blocker-free-input')).toHaveCount(0)
})

// Dismissing silences the banner; the park is still live, so the inline form
// stays — marked as dismissed — and keeps what was staged in it.
test('a banner dismissal keeps the inline request and its draft', async ({ page }) => {
  const traceId = await seed(page)
  const cards = [questionCard(traceId, [
    { question: 'Keep me?', header: '', multiSelect: false,
      options: [opt(0, 'Yes'), opt(1, 'No')] },
  ])]
  const sent = await stubFeed(page, cards)
  await page.route('**/api/agent-messages/*/dismiss', async (route) => {
    cards[0] = { ...cards[0], dismissed: true }
    await route.fulfill({ json: { dismissed: true } })
  })
  await openCollapsed(page, traceId)
  const form = inline(page)
  await form.getByRole('radio', { name: /No/ }).click()

  await page.locator('.blocker-banner').getByRole('button', { name: /^Dismiss/ }).click()
  await expect(page.locator('.blocker-banner')).toHaveCount(0)
  await expect(form).toContainText('Dismissed from the banner')
  await expect(form.getByRole('radio', { name: /No/ })).toHaveAttribute('aria-checked', 'true')
  await expect(form.getByTestId('inline-request-submit')).toBeEnabled()

  // A route entry re-reads the feed; the silenced card and its draft survive it.
  await spaGo(page, '/trace/sessions')
  await openCollapsed(page, traceId, 'conversation', { spa: true })
  await expect(inline(page).getByRole('radio', { name: /No/ })).toHaveAttribute('aria-checked', 'true')
  await inline(page).getByTestId('inline-request-submit').click()
  await expect.poll(() => sent.length).toBe(1)
  expect(sent[0].body).toMatchObject({ option_index: 1, label: 'No' })
  await expect(page.getByTestId('inline-requests')).toHaveCount(0)
})

test('test_inline_request_without_channel', async ({ page }) => {
  const traceId = await seed(page)
  const cards = [
    questionCard(traceId, [
      { question: 'Unreachable ask?', header: 'Ctx line', multiSelect: false,
        options: [opt(0, 'Keep'), opt(1, 'Drop')] },
      { question: 'Second unreachable?', header: '', multiSelect: true,
        options: [opt(0, 'Alpha'), opt(1, 'Beta')] },
    ], { answerable: null, bridge_reachable: false, dismissed: true }),
    card(traceId, {
      msg_key: 'plan-pending', kind: 'tool', answerable: null, sdk_owned: false,
      title: 'Permission', question: 'Run the migration?', tool_name: 'Bash',
      requested_permission: 'alembic upgrade head', options: [],
    }),
  ]
  const sent = await stubFeed(page, cards)

  for (const view of ['conversation', 'timeline', 'log', 'pane', 'messages']) {
    await openCollapsed(page, traceId, view)
    const ask = inline(page).filter({ hasText: 'Unreachable ask?' })
    await expect(ask, view).toBeVisible()
    await expect(ask).toContainText('Ctx line')
    await expect(ask).toContainText('Dismissed from the banner')
    await expect(ask.getByTestId('inline-request-reason')).toContainText('No delivery channel')
    await expect(ask.getByText('Keep')).toBeVisible()
    await expect(ask.getByText('Second unreachable?')).toBeVisible()
    await expect(ask.getByText('Beta')).toBeVisible()
    await expect(ask.getByRole('radio')).toHaveCount(0)
    await expect(ask.getByTestId('inline-request-submit')).toHaveCount(0)
    await expect(ask.getByRole('button', { name: /Open live session/ })).toBeEnabled()

    const gated = inline(page).filter({ hasText: 'Run the migration?' })
    await expect(gated.getByTestId('inline-request-action')).toContainText('alembic upgrade head')
    await expect(gated.getByTestId('inline-request-reason')).toContainText('Only a session regin launched')
    await expect(gated.getByRole('button', { name: /^(Allow|Deny|Confirm)$/ })).toHaveCount(0)
  }
  expect(sent).toEqual([])
})

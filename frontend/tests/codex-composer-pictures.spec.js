import { randomUUID } from 'node:crypto'
import { mkdir, mkdtemp, realpath, rm, writeFile } from 'node:fs/promises'
import { homedir, tmpdir } from 'node:os'
import { basename, join } from 'node:path'
import { test, expect } from './auth-fixture.js'

test.afterEach(async ({ page }) => {
  await page.unrouteAll({ behavior: 'ignoreErrors' })
})

const pictures = [
  'iVBORw0KGgoAAAANSUhEUgAAAAIAAAAECAIAAAArjXluAAAAEElEQVR42mM4oaEBRAzYKAB/nAjB1BwJlwAAAABJRU5ErkJggg==',
  'iVBORw0KGgoAAAANSUhEUgAAAAMAAAAECAIAAADETxJQAAAAEElEQVR42mM4oaEBQQx4WQAONw0hwo0ilwAAAABJRU5ErkJggg==',
]

async function openComposer(page, surface, traceId, { cwd, reply = 'fixture reply', touched } = {}) {
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const now = new Date().toISOString()
  const response = await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` },
    data: [
      ...(cwd ? [{ trace_id: traceId, span_id: `start-${traceId}`, name: 'session.start',
        start_time: now, attributes: { cwd, agent_type: 'codex', is_test: true } }] : []),
      { trace_id: traceId, span_id: `prompt-${traceId}`, name: 'prompt', start_time: now,
        attributes: { text: 'fixture', agent_type: 'codex', is_test: true } },
      ...(touched ? [{ trace_id: traceId, span_id: `touched-${traceId}`, name: 'tool.Read',
        start_time: now, attributes: { file_path: touched, agent_type: 'codex', is_test: true } }] : []),
      { trace_id: traceId, span_id: `response-${traceId}`, name: 'assistant_response',
        start_time: now, attributes: { text: reply, is_test: true } },
    ],
  })
  expect(response.ok()).toBeTruthy()
  await page.route(`**/api/sessions/${traceId}/bridge-commands`, route =>
    route.fulfill({ json: { commands: [] } }))
  await page.route(`**/api/sessions/${traceId}/map*`, async (route) => {
    const res = await route.fetch()
    await route.fulfill({ response: res, json: {
      ...await res.json(), ended_at: null, sdk_owned: true, bridge_reachable: true,
      phase: 'idle', agent_phase: { main: 'idle' },
    } })
  })
  if (surface === 'live') {
    await page.goto(`/live/${traceId}`)
  } else {
    await page.goto(`/trace/sessions/${traceId}?view=conversation`)
    await page.getByTestId('followup-pill').click()
  }
}

for (const [surface, textareaId, sendId, attachmentsId] of [
  ['live', 'live-composer-ta', 'live-composer-send', 'live-composer-attachments'],
  ['follow-up', 'followup-textarea', 'followup-send', 'followup-attachments'],
]) {
  test(`test_codex_paste_reaches_active_turn via the ${surface} composer`, async ({ page }) => {
    const traceId = randomUUID()
    await openComposer(page, surface, traceId)
    const textarea = page.getByTestId(textareaId)
    const send = page.getByTestId(sendId)
    const previews = page.getByTestId(attachmentsId).locator('img')
    const uploads = []
    const sends = []
    let releaseUpload
    const uploading = new Promise(resolve => { releaseUpload = resolve })
    await page.route(`**/api/sessions/${traceId}/bridge-attachments`, async (route) => {
      uploads.push(route.request().postDataJSON().data_b64)
      await uploading
      await route.continue()
    })
    await page.route(`**/api/sessions/${traceId}/bridge-send`, async (route) => {
      sends.push(route.request().postDataJSON())
      await route.fulfill({ json: sends.length === 1
        ? { delivered: false, detail: '[Image #3] is missing or has already been used' }
        : { delivered: true, id: 1, detail: 'prompt queued' } })
    })

    await textarea.fill('compare ')
    await textarea.evaluate((el, images) => {
      const clipboardData = new DataTransfer()
      images.forEach((image, i) => {
        const bytes = Uint8Array.from(atob(image), c => c.charCodeAt(0))
        clipboardData.items.add(new File([bytes], `image-${i}.png`, { type: 'image/png' }))
      })
      el.dispatchEvent(new ClipboardEvent('paste', { clipboardData, cancelable: true }))
    }, pictures)
    try {
      await expect.poll(() => uploads.length).toBe(1)
      await expect(send).toBeDisabled()
      await textarea.press('Control+Enter')
      expect(sends).toEqual([])
    } finally {
      releaseUpload()
    }
    await expect(textarea).toHaveValue('compare [Image #1] [Image #2] ')
    await expect(previews).toHaveCount(2)
    expect(uploads).toEqual(pictures)

    const invalid = 'compare [Image #2] [Image #1] [Image #3]'
    await textarea.fill(invalid)
    await send.click()
    await expect(page.getByText('[Image #3] is missing or has already been used')).toBeVisible()
    await expect(textarea).toHaveValue(invalid)
    await expect(previews).toHaveCount(2)

    const corrected = 'compare [Image #2] [Image #1] [Image #2]'
    await textarea.fill(corrected)
    await send.click()
    await expect(textarea).toHaveValue('')
    await expect(previews).toHaveCount(0)
    expect(sends).toEqual([{ text: invalid }, { text: corrected }])
  })
}

async function checkSkillHint(page, surface, textareaId, sendId, acceptKey) {
  const traceId = randomUUID()
  const sends = []
  let requests = 0
  await page.route(`**/api/sessions/${traceId}/bridge-skills`, route => {
    requests++
    if (requests === 1) return route.fulfill({ status: 400, json: { error: 'Skill lookup failed' } })
    return route.fulfill({ json: { skills: [
      { name: 'read', description: 'Read the sources', source: 'user', id: 'read-id' },
      { name: 'review', description: 'Review the changes', source: 'project', id: 'review-id' },
      { name: 'write', description: 'Write a report', source: 'other', id: 'write-id' },
    ] } })
  })
  await page.route(`**/api/sessions/${traceId}/bridge-send`, route => {
    sends.push(route.request().postDataJSON())
    return route.fulfill({ json: sends.length === 1
      ? { delivered: false, detail: 'Codex skill $review is unavailable or has changed' }
      : { delivered: true, id: 2 } })
  })
  await openComposer(page, surface, traceId)
  const textarea = page.getByTestId(textareaId)
  const menu = page.getByRole('listbox', { name: '$ skill', exact: true })
  await expect(page.getByTestId('composer-skill-hint')).toBeVisible()
  await page.getByTestId('composer-skill-hint').click()
  await expect(menu.getByRole('alert')).toHaveText('Skill lookup failed')
  await textarea.press('Escape')
  await expect(menu).toHaveCount(0)
  await expect(textarea).toHaveValue('$')

  await textarea.fill('🛠 before  after.')
  await textarea.evaluate(el => el.setSelectionRange(10, 10))
  await textarea.pressSequentially('$RE')
  await expect(menu.getByRole('option')).toHaveCount(2)
  await expect(menu.getByRole('option').last()).toContainText('Review the changes')
  await expect(menu.getByRole('option').last()).toContainText('project')
  await textarea.press('ArrowDown')
  await textarea.press(acceptKey)
  await expect(textarea).toHaveValue('🛠 before $review after.')
  await expect(menu).toHaveCount(0)
  expect(sends).toEqual([])

  await page.getByTestId(sendId).click()
  await expect(page.getByText('Codex skill $review is unavailable or has changed')).toBeVisible()
  await expect(textarea).toHaveValue('🛠 before $review after.')
  expect(sends[0]).toEqual({ text: '🛠 before $review after.',
    skill: { name: 'review', id: 'review-id', start: 9 } })

  await textarea.evaluate(el => el.setSelectionRange(el.value.length, el.value.length))
  await textarea.pressSequentially(' $wr')
  await menu.getByRole('option', { name: /\$write/ }).click()
  await expect(textarea).toHaveValue('🛠 before $review after. $write')
  expect(sends).toHaveLength(1)
  await textarea.fill('literal $HOME')
  await page.getByTestId(sendId).click()
  await expect(textarea).toHaveValue('')
  expect(sends[1]).toEqual({ text: 'literal $HOME' })
}

test('test_codex_skill_hint_interaction in the live composer', async ({ page }) => {
  await checkSkillHint(page, 'live', 'live-composer-ta', 'live-composer-send', 'Enter')
})

test('test_codex_skill_hint_interaction in the follow-up composer', async ({ page }) => {
  await checkSkillHint(page, 'follow-up', 'followup-textarea', 'followup-send', 'Tab')
})

async function checkExternalFileSuggestion(page, surface, textareaId) {
  const root = await mkdtemp(join(tmpdir(), 'regin-preview-'))
  const home = await mkdtemp(join(homedir(), 'regin-preview-test-'))
  try {
    const cwd = join(root, 'workspace')
    const sibling = join(root, 'sibling')
    await mkdir(cwd)
    await mkdir(sibling)
    const name = 'outside report.txt'
    const outside = join(sibling, name)
    const homeFile = join(home, 'home report.txt')
    await writeFile(outside, 'Outside report')
    await writeFile(homeFile, 'Home report')
    const traceId = randomUUID()
    const queries = new Map([
      ['../sibling/outside re', `../sibling/${name}`],
      [join(sibling, 'outside'), outside],
      [`~/${basename(home)}/home`, homeFile],
    ])
    await page.route(`**/api/sessions/${traceId}/bridge-files?*`, async (route) => {
      const response = await route.fetch()
      if ((await response.json()).detail !== 'bridge disabled') return route.fulfill({ response })
      const query = new URL(route.request().url()).searchParams.get('q')
      const path = queries.get(query) || (query === '../sibling/outside' ? `../sibling/${name}` : null)
      return route.fulfill({ json: { files: path ? [{ kind: 'file', path }] : [] } })
    })
    await openComposer(page, surface, traceId, { cwd })
    const draft = page.getByTestId(textareaId)
    const menu = page.getByTestId('live-command-menu')

    await draft.fill('read @outside')
    await expect(menu.getByTestId('live-command-empty')).toBeVisible()
    for (const [query, path] of queries) {
      await draft.fill(`read @${query}`)
      await expect(menu.getByRole('option')).toContainText(path)
      await draft.press('Enter')
      await expect(draft).toHaveValue(`read @"${path}" `)
    }
    await draft.fill('review @../sibling/outside')
    await menu.getByTestId('file-suggestion-open').click()
    await expect(page.getByTestId('external-preview-path')).toHaveText(await realpath(outside))
    await page.getByTestId('external-preview-confirm').click()
    await expect(page.getByTestId('file-code-view')).toContainText('Outside report')
    await page.getByTestId('file-preview-close').click()
    await expect(draft).toHaveValue('review @../sibling/outside')
  } finally {
    await rm(root, { recursive: true, force: true })
    await rm(home, { recursive: true, force: true })
  }
}

test('test_codex_external_file_suggestion in the live composer', async ({ page }) => {
  await checkExternalFileSuggestion(page, 'live', 'live-composer-ta')
})

test('test_codex_external_file_suggestion in the follow-up composer', async ({ page }) => {
  await checkExternalFileSuggestion(page, 'follow-up', 'followup-textarea')
})

test('test_codex_explicit_external_preview', async ({ page }) => {
  const root = await mkdtemp(join(tmpdir(), 'regin-preview-'))
  try {
    const cwd = join(root, 'workspace')
    await mkdir(cwd)
    const outside = join(root, 'external report.md')
    const touched = join(root, 'previously read.txt')
    await writeFile(outside, '# Outside\n\n3\n4\n5\n6\nselected line\n')
    await writeFile(touched, 'Already authorized')
    const rawRequests = []
    const explicitRequests = []
    const sends = []
    page.on('request', request => {
      if (request.url().includes('/api/files/raw?')) rawRequests.push(request)
      if (request.url().endsWith('/api/files/conversation-preview')) explicitRequests.push(request)
      if (request.url().endsWith('/bridge-send')) sends.push(request)
    })
    const traceId = randomUUID()
    await openComposer(page, 'follow-up', traceId, { cwd, touched,
      reply: '[Outside](../external%20report.md#L7) · [Already read](../previously%20read.txt)\n\n![Outside image](../external%20report.md)' })
    const draft = page.getByTestId('followup-textarea')
    await draft.fill('keep this draft')
    const image = page.getByRole('img', { name: 'Outside image' })
    await expect(image).toHaveAttribute('data-session-refused', 'true')
    expect(rawRequests).toHaveLength(1)
    expect(explicitRequests).toHaveLength(0)

    const drawer = page.getByTestId('file-preview-drawer')
    const link = page.getByRole('link', { name: 'Outside', exact: true })
    await link.click()
    await expect(drawer.getByTestId('external-preview-path')).toHaveText(await realpath(outside))
    await drawer.getByRole('button', { name: 'Cancel' }).click()
    await expect(drawer).toHaveCount(0)
    expect(explicitRequests).toHaveLength(1)
    expect(explicitRequests[0].postDataJSON()).toEqual({ session: traceId, path: '../external report.md' })

    await link.click()
    await drawer.getByTestId('external-preview-confirm').click()
    await expect(drawer.getByTestId('file-code-view')).toContainText('selected line')
    await expect(drawer.locator('.view-overlays .fv-line-highlight')).toHaveCount(1)
    await expect(drawer.getByTestId('file-preview-open-page')).toHaveCount(0)
    expect(rawRequests).toHaveLength(1)
    await drawer.getByTestId('file-preview-close').click()

    await page.getByRole('link', { name: 'Already read' }).click()
    await expect(drawer.getByTestId('file-code-view')).toContainText('Already authorized')
    await expect(drawer.getByTestId('external-preview-confirm')).toHaveCount(0)
    await drawer.getByTestId('file-preview-close').click()
    await expect(draft).toHaveValue('keep this draft')
    expect(sends).toEqual([])
  } finally {
    await rm(root, { recursive: true, force: true })
  }
})

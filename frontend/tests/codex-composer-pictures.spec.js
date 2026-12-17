import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

const pictures = [
  'iVBORw0KGgoAAAANSUhEUgAAAAIAAAAECAIAAAArjXluAAAAEElEQVR42mM4oaEBRAzYKAB/nAjB1BwJlwAAAABJRU5ErkJggg==',
  'iVBORw0KGgoAAAANSUhEUgAAAAMAAAAECAIAAADETxJQAAAAEElEQVR42mM4oaEBQQx4WQAONw0hwo0ilwAAAABJRU5ErkJggg==',
]

async function openComposer(page, surface, traceId) {
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const now = new Date().toISOString()
  const response = await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` },
    data: [
      { trace_id: traceId, span_id: `prompt-${traceId}`, name: 'prompt', start_time: now,
        attributes: { text: 'fixture', agent_type: 'codex', is_test: true } },
      { trace_id: traceId, span_id: `response-${traceId}`, name: 'assistant_response',
        start_time: now, attributes: { text: 'fixture reply', is_test: true } },
    ],
  })
  expect(response.ok()).toBeTruthy()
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

import { test, expect } from './auth-fixture.js'
import { API_BASE } from './helpers/api-base.js'
import { workbenchPath } from './feature-page.js'

const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const marker = name => name.charCodeAt(0)
const file = name => ({
  name, mimeType: 'image/png', buffer: Buffer.concat([png, Buffer.from([marker(name)])]),
})
const isCreate = response => response.url().endsWith('/api/defects') && response.request().method() === 'POST'

async function openDraft(page, initial = async () => {}) {
  await page.addInitScript(() => localStorage.setItem('regin_editor_mode:compose', 'source'))
  await page.goto('/defects')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  async function post(path, data) {
    const response = await page.request.post(API_BASE + '/api' + path, {
      data, headers: { Authorization: `Bearer ${token}` },
    })
    expect(response.ok(), await response.text()).toBe(true)
    return response.json()
  }
  const feature = await post('/features', { title: `Defect images ${crypto.randomUUID()}` })
  await initial(post, feature.id)
  await page.goto(workbenchPath(feature.id))
  await page.getByTestId('feature-new-defect').click()
  return page.getByTestId('new-defect')
}

async function paste(box, ...names) {
  await box.evaluate((node, { bytes, names }) => {
    const data = new DataTransfer()
    for (const name of names) {
      data.items.add(new File([new Uint8Array([...bytes, name.charCodeAt(0)])], name, { type: 'image/png' }))
    }
    node.dispatchEvent(new ClipboardEvent('paste', { clipboardData: data, bubbles: true, cancelable: true }))
  }, { bytes: [...png], names })
}

async function submit(page) {
  const created = page.waitForResponse(isCreate)
  await page.getByTestId('new-defect-submit').click()
  const response = await created
  expect(response.ok(), await response.text()).toBe(true)
  return response.json()
}

async function expectDetail(page, id, indices, names = []) {
  await page.goto(`/defects/${id}`)
  const pictures = page.getByTestId('defect-symptom-image')
  await expect(pictures).toHaveCount(indices.length)
  for (const [index, idx] of indices.entries()) {
    await expect(pictures.nth(index)).toHaveAttribute('data-idx', String(idx))
    await expect.poll(() => pictures.nth(index).evaluate(img => img.naturalWidth)).toBe(1)
    const expected = names[index]
    if (expected) {
      const lastByte = await pictures.nth(index).evaluate(async img => {
        const response = await fetch(img.src)
        return new Uint8Array(await response.arrayBuffer()).at(-1)
      })
      expect(lastByte).toBe(marker(expected))
    }
  }
}

test('test_defect_image_placeholders', async ({ page }) => {
  const form = await openDraft(page)
  const box = form.getByTestId('new-defect-symptom')
  await box.fill('前后')
  await box.evaluate(node => node.setSelectionRange(1, 1))
  await paste(box, 'one.png', 'two.png')
  await expect(box).toHaveValue('前\n![](image:1)\n\n![](image:2)\n后')
  await form.getByTestId('task-image-file').setInputFiles(file('three.png'))
  await form.getByRole('button', { name: /Remove.*two\.png/i }).click()
  await expect(box).toHaveValue('前\n![](image:1)\n\n![](image:3)\n后')
  await form.getByTestId('editor-mode-rich').click()
  const rich = form.getByTestId('new-defect-symptom')
  const thumbs = form.getByTestId('task-image-thumb').locator('img')
  const previews = rich.locator('img[data-idx]')
  await expect(previews).toHaveCount(2)
  for (const index of [0, 1]) {
    await expect(previews.nth(index)).toHaveAttribute('src', await thumbs.nth(index).getAttribute('src'))
  }
  await form.getByTestId('task-image-thumb').first().click()
  await expect(page.getByTestId('task-image-lightbox').locator('img')).toBeVisible()
  await page.keyboard.press('Escape')
  await page.route('**/api/defects/*/attachments', route => {
    const body = route.request().postDataJSON()
    return route.continue(body.idx === 3 ? { postData: { ...body, idx: 7 } } : {})
  })
  await rich.getByText('后', { exact: true }).click()
  await rich.press('End')
  await form.getByTestId('editor-image-picker').setInputFiles(file('four.png'))
  await expect(previews).toHaveCount(3)
  await form.getByRole('button', { name: 'Remove four.png' }).click()
  await expect(previews).toHaveCount(2)
  const { defect } = await submit(page)
  await expect(form).toBeHidden()
  await expectDetail(page, defect.id, [4, 7], ['one.png', 'three.png'])
})

test('test_defect_image_partial_retry', async ({ page }) => {
  const form = await openDraft(page)
  await form.getByTestId('editor-mode-rich').click()
  const rich = form.getByTestId('new-defect-symptom')
  await rich.fill('partial upload')
  await paste(rich, 'one.png', 'two.png')
  await expect(rich.locator('img[data-idx]')).toHaveCount(2)
  const attempts = []
  let creates = 0
  page.on('response', response => { if (isCreate(response)) creates++ })
  await page.route('**/api/defects/*/attachments', route => {
    const { idx } = route.request().postDataJSON()
    attempts.push(idx)
    if (attempts.length === 2) {
      return route.fulfill({ status: 400, json: { error: 'second picture refused' } })
    }
    return route.continue(idx === 1 ? { postData: { ...route.request().postDataJSON(), idx: 2 } } : {})
  })
  const { defect } = await submit(page)
  const error = form.getByTestId('new-defect-upload-error')
  await expect(error).toContainText(`#${defect.id}`)
  await expect(error).toContainText('second picture refused')
  await expect(error).toContainText('two.png')
  await expect(error).not.toContainText('one.png')
  await page.getByTestId('new-defect-submit').click()
  await expect(form).toBeHidden()
  expect(creates).toBe(1)
  expect(attempts).toEqual([1, 2, 2])
  await expectDetail(page, defect.id, [3, 4], ['one.png', 'two.png'])
})

test('test_defect_image_dedup', async ({ page }) => {
  let prior
  const original = 'duplicate symptom'
  const form = await openDraft(page, async (post, feature_id) => {
    const result = await post('/defects', { symptom: original, feature_id })
    prior = result.defect
    await post(`/defects/${prior.id}/attachments`, { idx: 1, filename: 'old.png', data_b64: png.toString('base64') })
  })
  const box = form.getByTestId('new-defect-symptom')
  await box.fill('DUPLICATE symptom')
  await paste(box, 'new.png')
  await expect(box).toHaveValue(/!\[\]\(image:1\)/)
  const { defect, outcome } = await submit(page)
  expect(outcome).toBe('deduped')
  expect(defect.id).toBe(prior.id)
  expect(defect.symptom).toBe(original)
  await expect(form).toBeHidden()
  await expectDetail(page, prior.id, [])
  const strip = page.getByTestId('defect-images')
  await expect(strip.getByRole('img', { name: 'old.png' })).toBeVisible()
  await expect(strip.getByRole('img', { name: 'new.png' })).toBeVisible()
})

test('test_abandoned_defect_image_keeps_missing_reference', async ({ page }) => {
  let post
  const form = await openDraft(page, apiPost => { post = apiPost })
  const box = form.getByTestId('new-defect-symptom')
  await box.fill('abandoned upload')
  await paste(box, 'one.png', 'two.png')
  await page.route('**/api/defects/*/attachments', async route => {
    const body = route.request().postDataJSON()
    if (body.idx === 2) {
      const path = new URL(route.request().url()).pathname.slice('/api'.length)
      const extra = await post(path, { idx: 2, filename: 'elsewhere.png', data_b64: png.toString('base64') })
      const reader = await page.context().newPage()
      await reader.goto(path.replace('/attachments', ''))
      await expect(reader.getByTestId('defect-images').getByRole('img', { name: 'elsewhere.png' })).toBeVisible()
      await expect(reader.locator('.dst-missing')).toHaveCount(2)
      await expect(reader.getByTestId('defect-symptom-image')).toHaveCount(0)
      await reader.close()
      expect(extra.attachment.idx).toBe(4)
      return route.fulfill({ status: 400, json: { error: 'refused' } })
    }
    return route.continue()
  })
  const { defect } = await submit(page)
  await expect(form.getByTestId('new-defect-upload-error')).toContainText('two.png')
  await page.getByRole('button', { name: 'Finish without remaining attachments' }).click()
  await expect(form).toBeHidden()
  const extra = await post(`/defects/${defect.id}/attachments`, { filename: 'later.png', data_b64: png.toString('base64') })
  expect(extra.attachment.idx).toBe(5)
  await expectDetail(page, defect.id, [3], ['one.png'])
  await expect(page.locator('.dst-missing')).toHaveCount(1)
})

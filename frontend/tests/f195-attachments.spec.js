/**
 * F195 S3 — the pipeline's 「图片」 surfaces became 「附件」: any file can be
 * picked, pasted or dropped, a picture still draws as a thumbnail, and a file
 * draws as a card (name, size, download, delete where writable) or, cited in
 * prose as `[label](attachment:N)`, as a chip.
 *
 * Stubbed: every assertion is about what the page renders and what it sends.
 * The storage and validation halves live in the backend suite.
 */
import { test, expect } from './auth-fixture.js'
import { workbenchPath } from './feature-page.js'

const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAE'
  + 'hQGAhKmMIQAAAABJRU5ErkJggg==', 'base64')
const ZIP = Buffer.from('PK\u0003\u0004 not really a zip, but not an image either')

const imageSummary = (idx) => ({ id: idx, idx, kind: 'image', filename: `image-${idx}.png`,
                                 media_type: 'image/png', byte_size: PNG.length })
const fileSummary = (idx, filename, byteSize, mediaType = 'application/zip') => (
  { id: idx, idx, kind: 'file', filename, media_type: mediaType, byte_size: byteSize })

// The rich face is the default editor; a drop is dispatched straight at it.
async function dropFile(locator, { name, type, text }) {
  await locator.evaluate((el, f) => {
    const dt = new DataTransfer()
    dt.items.add(new File([f.text], f.name, { type: f.type }))
    const box = el.getBoundingClientRect()
    el.dispatchEvent(new DragEvent('drop', {
      dataTransfer: dt, bubbles: true, cancelable: true,
      clientX: box.left + 8, clientY: box.top + 8,
    }))
  }, { name, type, text })
}

function task(overrides = {}) {
  return {
    id: 80, title: 'a task with attachments', body: '', status: 'idea',
    source: 'web', tags: [], links: [], params: {},
    autorun: false, project_id: null, priority: 'none', priority_rank: 4,
    parent_id: null, assignee: null, assignee_name: null, rounds: 1,
    created_at: '2026-11-02', updated_at: '2026-11-02',
    external_id: null, created_by: null, attachments: [],
    ...overrides,
  }
}

async function stubTask(page, body, { threads = () => [], onComment } = {}) {
  await page.route(/\/api\/tasks\/80$/, (route) =>
    route.fulfill({ json: { task: body, grain: { children: 0, runs: 0 } } }))
  await page.route(/\/api\/tasks\/80\/attachments\/\d+$/, (route) =>
    route.fulfill({ body: PNG, contentType: 'image/png' }))
  await page.route(/\/api\/tasks\/80\/comments$/, (route) => {
    if (route.request().method() === 'POST') {
      onComment?.(route.request().postDataJSON())
      return route.fulfill({ status: 201, json: { ok: true } })
    }
    return route.fulfill({ json: { threads: threads() } })
  })
  await page.route(/\/api\/tasks\/80\/links$/, (route) =>
    route.fulfill({ json: { links: [] } }))
}

test.use({ viewport: { width: 1280, height: 900 } })

test('test_attachment_ref_renders_chip', async ({ page }) => {
  await stubTask(page, task({
    body: '![](image:1) 见 [数据](attachment:2)\n\n[gone](attachment:9)',
    attachments: [imageSummary(1), fileSummary(2, 'data.zip', 2048)],
  }))
  await page.goto('/tasks/80')

  const body = page.getByTestId('task-body-view')
  await expect(body.locator('img:not(.att-chip-thumb)')).toHaveCount(1)
  await expect(body.locator('img:not(.att-chip-thumb)')).toHaveAttribute('src', /^blob:/)
  const chip = body.getByTestId('attachment-chip')
  await expect(chip).toHaveCount(1)
  await expect(chip).toContainText('data.zip')
  await expect(chip).toContainText('2 KB')
  // A reference to an idx the task does not carry stays readable text.
  await expect(body).toContainText('attachment:9 — no longer attached')
})

test('test_feature_attachments_section_uploads_file', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
  const uploads = []
  const attachments = []
  const ledger = () => ({
    id: 242, title: 'A feature with a data file', origin: 'native',
    external_ref: null, external_url: null, sync_error: null, body: 'spec',
    stage: { stage: 'building', blurb: 'being built', rounds: 1,
             claimed_at: null, open_defects: 0, escapes: 0 },
    synced_at: null, stage_live: true, attachments,
    cost: { usd: 1, sessions: 1, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 1000, gaps: {} },
    tokens: { input: 1, output: 1 },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0 },
    coverage: { declared_sessions: 1, all_sessions: 2, declared_usd: 1, all_usd: 2 },
  })
  await page.route(/\/api\/features\/242$/, (route) => route.fulfill({ json: ledger() }))
  await page.route(/\/api\/features\/242\/(tasks|defects)/, (route) =>
    route.fulfill({ json: { items: [] } }))
  await page.route(/\/api\/features\/242\/attachments$/, (route) => {
    const sent = route.request().postDataJSON()
    uploads.push(sent)
    const att = fileSummary(1, sent.filename, Buffer.from(sent.data_b64, 'base64').length)
    attachments.push(att)
    return route.fulfill({ status: 201, json: { attachment: att } })
  })
  await page.goto(workbenchPath(242, 'feature-images'))

  const section = page.getByTestId('wb-section-images')
  await expect(section.locator('.wbs-h')).toContainText('附件')
  await expect(page.locator('.wbs-h', { hasText: /^\s*图片\s*$/ })).toHaveCount(0)

  const card = page.getByTestId('feature-images')
  await expect(card.getByTestId('task-image-file')).not.toHaveAttribute('accept', /.+/)
  await card.getByTestId('task-image-file').setInputFiles({
    name: 'data.zip', mimeType: 'application/zip', buffer: ZIP,
  })

  await expect.poll(() => uploads.length).toBe(1)
  expect(uploads[0].filename).toBe('data.zip')
  const file = card.getByTestId('attachment-file-card')
  await expect(file).toHaveCount(1)
  await expect(file.getByTestId('attachment-file-name')).toHaveText('data.zip')
  await expect(file.getByTestId('attachment-file-size')).toHaveText(`${ZIP.length} B`)
  await expect(file.getByTestId('attachment-download')).toBeVisible()
  await expect(file.getByTestId('attachment-remove')).toBeVisible()
  await expect(card.locator('.task-image-thumb')).toHaveCount(0)
})

test('test_task_composer_attaches_file', async ({ page }) => {
  const sent = { create: null, uploads: [] }
  const created = task({ id: 501, title: 'with a spec pdf' })
  await page.route(/\/api\/tasks(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      sent.create = route.request().postDataJSON()
      return route.fulfill({ status: 201, json: { task: created } })
    }
    return route.fallback()
  })
  await page.route(/\/api\/tasks\/501\/attachments$/, (route) => {
    const body = route.request().postDataJSON()
    sent.uploads.push(body)
    return route.fulfill({ status: 201, json: { attachment: fileSummary(body.idx, body.filename, 12, 'application/pdf') } })
  })
  await page.goto('/tasks')
  await page.getByTestId('task-new').click()
  const dialog = page.getByTestId('task-composer')
  await expect(dialog).toBeVisible()
  await dialog.getByTestId('task-title').fill('with a spec pdf')

  const face = dialog.getByTestId('task-body-compose-rich')
  await face.click()
  await dropFile(face, { name: 'spec.pdf', type: 'application/pdf', text: '%PDF-1.4 tiny' })
  await expect(dialog.getByTestId('attachment-file-card')).toContainText('spec.pdf')
  await expect(dialog.locator('.task-image-thumb')).toHaveCount(0)

  await dialog.getByTestId('task-submit').click()
  await expect.poll(() => sent.uploads.length).toBe(1)
  expect(sent.create.body).toContain('[spec.pdf](attachment:1)')
  expect(sent.uploads[0]).toMatchObject({ idx: 1, filename: 'spec.pdf' })
})

test('test_comment_composer_attaches_file', async ({ page }) => {
  const posts = []
  const ZIP_B64 = ZIP.toString('base64')
  const threads = () => (posts.length ? [{
    id: 1, resolution_state: 'open', comments: [{
      id: 301, author_kind: 'human', created_at: '2026-11-02T00:00:00+00:00',
      body: posts[0].body,
      attachments: posts[0].attachments.map((a) => ({
        idx: a.idx, kind: 'file', filename: a.filename, media_type: 'application/zip',
        byte_size: Buffer.from(a.data_b64, 'base64').length })),
    }],
  }] : [])
  await stubTask(page, task(), { threads, onComment: (b) => posts.push(b) })
  await page.route(/\/api\/comments\/301\/attachments\/1$/, (route) => route.fulfill({
    body: ZIP, contentType: 'application/zip',
    headers: { 'Content-Disposition': "attachment; filename*=UTF-8''trace.zip" },
  }))
  await page.goto('/tasks/80')

  const draft = page.getByTestId('task-comment-draft-rich')
  await draft.click()
  await dropFile(draft, { name: 'trace.zip', type: 'application/zip', text: ZIP.toString('latin1') })
  await expect(page.getByTestId('task-comments').getByTestId('attachment-file-card'))
    .toContainText('trace.zip')
  await page.getByTestId('task-comment-submit').click()

  await expect.poll(() => posts.length).toBe(1)
  expect(posts[0].body).toContain('[trace.zip](attachment:1)')
  expect(posts[0].attachments).toEqual([expect.objectContaining({ idx: 1, filename: 'trace.zip' })])
  expect(posts[0].images).toBeUndefined()
  expect(posts[0].attachments[0].data_b64).toBe(ZIP_B64)

  const chip = page.locator('.tc-comment').getByTestId('attachment-chip')
  await expect(chip).toContainText('trace.zip')
  const download = page.waitForEvent('download')
  await chip.click()
  expect((await download).suggestedFilename()).toBe('trace.zip')
})

test('test_new_defect_dialog_attaches_file', async ({ page }) => {
  const sent = { create: null, uploads: [] }
  const row = {
    id: 9001, feature_id: null, feature_title: null, symptom: 'the run crashed',
    status: 'open', round: 0, blamed_event_kind: null, missing_check: null,
    suspect_paths: [], fix_task_id: null, fix_state: null,
    triage_state: null, triage_reason: null, queue_position: 'queue',
    attachments: [], opened_at: '2026-11-02 12:00:00', updated_at: '2026-11-02 12:00:00',
    closed_at: null,
  }
  await page.route(/\/api\/defects(\?.*)?$/, (route) => {
    if (route.request().method() === 'POST') {
      sent.create = route.request().postDataJSON()
      return route.fulfill({ status: 201, json: { ok: true, defect: row } })
    }
    return route.fulfill({ json: { items: [], population: 0,
      pagination: { total: 0, page: 0, size: 50, has_next: false, has_prev: false } } })
  })
  await page.route(/\/api\/defects\/9001\/attachments$/, (route) => {
    const body = route.request().postDataJSON()
    sent.uploads.push(body)
    const att = fileSummary(body.idx ?? 1, body.filename, 9, 'text/plain')
    row.attachments = [att]
    return route.fulfill({ status: 201, json: { attachment: att } })
  })
  await page.route(/\/api\/defects\/9001$/, (route) => route.fulfill({ json: { defect: row } }))
  await page.goto('/defects')
  await page.locator('#pipeline-actions [data-testid="defect-new"]').click()

  const dialog = page.getByTestId('new-defect')
  await dialog.getByTestId('new-defect-symptom').click()
  await page.keyboard.type('the run crashed')
  await dialog.getByTestId('task-image-file').setInputFiles({
    name: 'run.log', mimeType: 'text/plain', buffer: Buffer.from('boom\ntrace\n'),
  })
  await expect(dialog.getByTestId('attachment-file-card')).toContainText('run.log')
  await page.getByTestId('new-defect-submit').click()

  await expect.poll(() => sent.uploads.length).toBe(1)
  expect(sent.uploads[0].filename).toBe('run.log')

  await page.goto('/defects/9001')
  const strip = page.getByTestId('defect-images')
  await expect(strip).toHaveAttribute('aria-label', 'Attachments')
  await expect(strip.getByTestId('attachment-file-card')).toContainText('run.log')
})

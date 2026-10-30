/**
 * Feature #191 — a feature's two readings under the pixel theme, "pixel
 * lite": the shell's geometry on a page whose words stay readable. Silkscreen
 * sets labels only, never above 11px; a title, a lead or a section heading
 * is never set in it; classic draws no pixel part at all.
 */
import { mkdirSync } from 'node:fs'
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

const SHOTS = process.env.F191_SHOTS
const MAX_SILKSCREEN_PX = 11

async function seed(request) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  const headers = { Authorization: `Bearer ${token}` }
  const post = async (path, data) => {
    const res = await request.post(`${API_BASE}${path}`, { headers, data })
    if (!res.ok()) throw new Error(`${path}: ${res.status()} ${await res.text()}`)
    return res.json()
  }
  const stamp = Date.now()
  const feature = await post('/api/features', {
    title: `Pixel lite reading ${stamp}`,
    body: [
      '# Pixel lite',
      '',
      'The feature page keeps its words in reading faces while the shell theme frames them.',
      '',
      '## Acceptance',
      '',
      '- Titles are never set in Silkscreen',
      '- Every Silkscreen label is 11px or smaller',
      '- Classic draws no level track and no sprite',
    ].join('\n'),
  })
  await post('/api/tasks', { title: `Pixel lite task A ${stamp}`, feature_id: feature.id, priority: 'high' })
  await post('/api/tasks', { title: `Pixel lite task B ${stamp}`, feature_id: feature.id })
  await post('/api/defects', { symptom: `Pixel lite defect ${stamp}`, feature_id: feature.id })
  return feature
}

const plTheme = page => page.evaluate(() => document.documentElement.getAttribute('data-pl-theme'))

// Every visible Silkscreen run on the page with its size, and the faces of
// the words that must stay readable.
const typeAudit = page => page.evaluate((max) => {
  const visible = el => {
    const r = el.getBoundingClientRect()
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'
  }
  const oversized = []
  for (const el of document.querySelectorAll('[data-pl-part="ledger-page"] *')) {
    const cs = getComputedStyle(el)
    if (!/^"?Silkscreen/.test(cs.fontFamily) || !visible(el)) continue
    if (!el.childNodes.length || ![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue
    const px = parseFloat(cs.fontSize)
    if (px > max) oversized.push(`${el.getAttribute('data-pl-part') || el.tagName}.${el.className}:${px}px "${el.textContent.trim().slice(0, 24)}"`)
  }
  const face = sel => [...document.querySelectorAll(sel)].filter(visible).map(el => getComputedStyle(el).fontFamily)
  return {
    oversized,
    titles: face('[data-pl-part="page-title"], [data-pl-part="section-title"], [data-pl-part="lead"]'),
    silkscreen: face('[data-pl-part="ledger-page"] [data-pl-part]').filter(f => /^"?Silkscreen/.test(f)).length,
  }
}, MAX_SILKSCREEN_PX)

async function shoot(page, name) {
  if (!SHOTS) return
  mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

test.describe('feature page under pixel', () => {
  test.use({ pipelineTheme: 'pixel', viewport: { width: 1440, height: 900 } })

  for (const appearance of ['light', 'dark']) {
    test(`both readings stay legible in ${appearance}`, async ({ page, request }) => {
      const feature = await seed(request)
      await page.addInitScript((t) => localStorage.setItem('regin_theme', t), appearance)

      await page.goto(`/features/${feature.id}`)
      await expect(page.getByTestId('feature-overview')).toBeVisible()
      await expect.poll(() => plTheme(page)).toBe('pixel')
      await expect.poll(() => page.evaluate(() => document.fonts.check('12px Silkscreen'))).toBe(true)
      await expect(page.getByTestId('fact-tasks')).not.toContainText('Loading')

      // The level track stands in the kicker, the bot at BUILD's neighbour SPEC.
      const level = page.locator('[data-pl-part="stage-row"] [data-pl-part="level"]')
      await expect(level).toBeVisible()
      await expect(level.locator('[data-pl-glyph="feature.building"]')).toBeVisible()
      await expect(page.getByTestId('pipeline-theme-switch')).toBeVisible()

      let audit = await typeAudit(page)
      expect(audit.oversized).toEqual([])
      expect(audit.silkscreen).toBeGreaterThan(5)
      for (const face of audit.titles) expect(face).not.toMatch(/Silkscreen/)
      expect(audit.titles.length).toBeGreaterThanOrEqual(2)
      await shoot(page, `overview-${appearance}`)

      await page.getByTestId('feature-view-workbench').click()
      await expect(page.getByTestId('feature-workbench')).toBeVisible()
      await expect(page.getByTestId('feature-tasks-list')).toBeVisible()
      await expect(page.locator('[data-pl-glyph="wb.plan"]')).toBeVisible()
      await expect(page.locator('[data-pl-part="section"][data-open]')).toHaveCount(2)

      audit = await typeAudit(page)
      expect(audit.oversized).toEqual([])
      for (const face of audit.titles) expect(face).not.toMatch(/Silkscreen/)
      expect(audit.titles.length).toBeGreaterThanOrEqual(8)

      // D366: the project picker is a word in the kicker, not a 32px field
      // whose label floats above the rest of the line.
      const pick = await page.getByTestId('feature-project-select').boundingBox()
      expect(pick.height).toBeLessThanOrEqual(20)
      if (appearance === 'dark') {
        const grounds = await page.evaluate(() => {
          const bg = sel => getComputedStyle(document.querySelector(sel)).backgroundColor
          const probe = document.createElement('div')
          probe.style.background = 'var(--pl-page)'
          document.querySelector('[data-pl-part="ledger-page"]').append(probe)
          const page = getComputedStyle(probe).backgroundColor
          probe.remove()
          return { page, section: bg('[data-pl-part="section"]'), nav: bg('[data-pl-part="wb-nav"]') }
        })
        expect(grounds.section).toBe(grounds.page)
        expect(grounds.nav).toBe(grounds.page)
      }
      await shoot(page, `workbench-${appearance}`)
    })
  }

  // D367: the app-wide confirm is mounted outside the shell, yet a confirm
  // raised from a shell page wears the shell's dialog.
  test('the reattribute confirm wears the pixel dialog', async ({ page, request }) => {
    const feature = await seed(request)
    await page.goto(`/features/${feature.id}/workbench`)
    await expect(page.getByTestId('feature-workbench')).toBeVisible()
    await expect.poll(() => plTheme(page)).toBe('pixel')
    const verb = page.locator('[data-testid^="defect-verb-attribute-"]').first()
    const defectId = (await verb.getAttribute('data-testid')).split('-').pop()
    await verb.click()
    await page.getByTestId(`defect-attribute-picker-${defectId}`).fill(feature.title)
    await page.getByTestId(`defect-attribute-picker-${defectId}-option-${feature.id}`).click()
    await page.getByTestId(`defect-attribute-submit-${defectId}`).click()
    const box = page.getByRole('alertdialog')
    await expect(box).toBeVisible()
    await expect(box).toHaveAttribute('data-pl-part', 'dialog')
    await expect(box.locator('[data-pl-part="dialog-foot"] [data-pl-part="key--primary"]')).toBeVisible()
    expect(await box.evaluate(el => getComputedStyle(el).borderRadius)).toBe('0px')
    await box.getByRole('button', { name: /cancel/i }).click()
    await expect(box).toHaveCount(0)
  })
})

test.describe('feature page under pixel on a phone, in Chinese', () => {
  test.use({ pipelineTheme: 'pixel', viewport: { width: 400, height: 860 } })

  test('the quest log is the strip and nothing scrolls sideways', async ({ page, request }) => {
    const feature = await seed(request)
    await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
    await page.goto(`/features/${feature.id}/workbench`)
    await expect(page.getByTestId('feature-workbench')).toBeVisible()
    await expect.poll(() => plTheme(page)).toBe('pixel')
    await expect(page.getByTestId('feature-tasks-list')).toBeVisible()
    await expect(page.getByTestId('workbench-nav')).toBeVisible()
    const audit = await typeAudit(page)
    expect(audit.oversized).toEqual([])
    const overflow = await page.evaluate(() => {
      const pane = document.querySelector('.content-scroll') || document.scrollingElement
      return pane.scrollWidth - pane.clientWidth
    })
    expect(overflow).toBeLessThanOrEqual(0)
    await shoot(page, 'workbench-phone-zh')
  })
})

test.describe('feature page under classic', () => {
  test.use({ pipelineTheme: 'classic', viewport: { width: 1440, height: 900 } })

  test('draws no pixel part', async ({ page, request }) => {
    const feature = await seed(request)
    await page.goto(`/features/${feature.id}/workbench`)
    await expect(page.getByTestId('feature-workbench')).toBeVisible()
    await expect.poll(() => plTheme(page)).toBe('classic')
    await expect(page.locator('[data-pl-part="level"]')).toHaveCount(0)
    await expect(page.locator('[data-pl-glyph]')).toHaveCount(0)
    const verb = page.locator('[data-testid^="defect-verb-attribute-"]').first()
    const defectId = (await verb.getAttribute('data-testid')).split('-').pop()
    await verb.click()
    await page.getByTestId(`defect-attribute-picker-${defectId}`).fill(feature.title)
    await page.getByTestId(`defect-attribute-picker-${defectId}-option-${feature.id}`).click()
    await page.getByTestId(`defect-attribute-submit-${defectId}`).click()
    await expect(page.getByRole('alertdialog')).toBeVisible()
    expect(await page.getByRole('alertdialog').evaluate(el => getComputedStyle(el).borderRadius)).not.toBe('0px')
    await page.getByRole('alertdialog').getByRole('button', { name: /cancel/i }).click()
    const audit = await typeAudit(page)
    expect(audit.silkscreen).toBe(0)
    await shoot(page, 'workbench-classic')
  })
})

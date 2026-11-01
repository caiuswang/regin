/**
 * Feature #194 — a task's page under the pixel theme, "pixel lite": the
 * shell's sheets, keys and status sprite on a page whose title and body stay
 * readable. Silkscreen sets labels only, never above 11px; the title and the
 * sheet headings are never set in it; classic draws no pixel part at all.
 */
import { mkdirSync } from 'node:fs'
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

const SHOTS = process.env.F194_SHOTS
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
  const feature = await post('/api/features', { title: `Pixel task feature ${stamp}` })
  const created = await post('/api/tasks', {
    title: `Pixel task ${stamp}`, feature_id: feature.id, priority: 'high', tags: ['pixel'],
    body: '# Pixel\n\nThe task page keeps its words in reading faces while the shell theme frames them.',
  })
  return { feature, task: created.task ?? created }
}

const plTheme = page => page.evaluate(() => document.documentElement.getAttribute('data-pl-theme'))

const typeAudit = page => page.evaluate((max) => {
  const visible = el => {
    const r = el.getBoundingClientRect()
    return r.width > 0 && r.height > 0 && getComputedStyle(el).visibility !== 'hidden'
  }
  const oversized = []
  for (const el of document.querySelectorAll('[data-pl-part="task-page"] *')) {
    const cs = getComputedStyle(el)
    if (!/^"?Silkscreen/.test(cs.fontFamily) || !visible(el)) continue
    if (![...el.childNodes].some(n => n.nodeType === 3 && n.textContent.trim())) continue
    const px = parseFloat(cs.fontSize)
    if (px > max) oversized.push(`${el.getAttribute('data-pl-part') || el.tagName}.${el.className}:${px}px "${el.textContent.trim().slice(0, 24)}"`)
  }
  const face = sel => [...document.querySelectorAll(sel)].filter(visible).map(el => getComputedStyle(el).fontFamily)
  return {
    oversized,
    titles: face('[data-pl-part="task-page"] [data-pl-part="page-title"], [data-pl-part="sheet"] h2'),
    silkscreen: face('[data-pl-part="task-page"] [data-pl-part]').filter(f => /^"?Silkscreen/.test(f)).length,
    sheets: [...document.querySelectorAll('[data-pl-part="sheet"]')].filter(visible)
      .map(el => getComputedStyle(el).borderRadius),
  }
}, MAX_SILKSCREEN_PX)

async function shoot(page, name) {
  if (!SHOTS) return
  mkdirSync(SHOTS, { recursive: true })
  await page.screenshot({ path: `${SHOTS}/${name}.png`, fullPage: true })
}

test.describe('task page under pixel', () => {
  test.use({ pipelineTheme: 'pixel', viewport: { width: 1440, height: 900 } })

  for (const appearance of ['light', 'dark']) {
    test(`test_task_page_pixel_${appearance}_legible`, async ({ page, request }) => {
      const { task } = await seed(request)
      await page.addInitScript((t) => localStorage.setItem('regin_theme', t), appearance)

      await page.goto(`/tasks/${task.id}`)
      await expect(page.getByTestId('task-facts')).toBeVisible()
      await expect.poll(() => plTheme(page)).toBe('pixel')
      await expect.poll(() => page.evaluate(() => document.fonts.check('12px Silkscreen'))).toBe(true)

      // The page sits under the shell: the Tasks tab lights, the switch shows.
      await expect(page.getByTestId('pipeline-tab-tasks')).toHaveAttribute('aria-current', 'page')
      await expect(page.getByTestId('pipeline-theme-switch')).toBeVisible()
      await expect(page.getByTestId('task-status-glyph')).toBeVisible()

      const audit = await typeAudit(page)
      expect(audit.oversized).toEqual([])
      expect(audit.silkscreen).toBeGreaterThan(3)
      for (const face of audit.titles) expect(face).not.toMatch(/Silkscreen/)
      expect(audit.titles.length).toBeGreaterThanOrEqual(4)
      expect(audit.sheets.length).toBeGreaterThanOrEqual(3)
      for (const radius of audit.sheets) expect(radius).toBe('0px')

      if (appearance === 'dark') {
        const grounds = await page.evaluate(() => {
          const probe = document.createElement('div')
          probe.style.background = 'var(--pl-page)'
          document.querySelector('[data-pl-part="task-page"]').append(probe)
          const page = getComputedStyle(probe).backgroundColor
          probe.remove()
          return { page, sheet: getComputedStyle(document.querySelector('[data-pl-part="sheet"]')).backgroundColor }
        })
        expect(grounds.sheet).toBe(grounds.page)
      }
      await shoot(page, `task-${appearance}`)

      // The page's own sheets wear the shell's dialog: the schedule editor and
      // the launch prompt, which no shell tab opens.
      for (const [opener, testid] of [['task-schedule-set', 'task-schedule-editor'], ['launch-prompt-open', 'launch-prompt-sheet']]) {
        await page.getByTestId(opener).click()
        const box = page.getByTestId(testid)
        await expect(box).toBeVisible()
        await expect(box).toHaveAttribute('data-pl-part', 'dialog')
        expect(await box.evaluate(el => getComputedStyle(el).borderRadius)).toBe('0px')
        await shoot(page, `task-${appearance}-${testid}`)
        await page.keyboard.press('Escape')
        await expect(box).toHaveCount(0)
      }
    })
  }
})

test.describe('task page under pixel on a phone, in Chinese', () => {
  test.use({ pipelineTheme: 'pixel', viewport: { width: 400, height: 860 } })

  test('test_task_page_pixel_phone_zh', async ({ page, request }) => {
    const { task } = await seed(request)
    await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
    await page.goto(`/tasks/${task.id}`)
    await expect(page.getByTestId('task-facts')).toBeVisible()
    await expect.poll(() => plTheme(page)).toBe('pixel')
    const audit = await typeAudit(page)
    expect(audit.oversized).toEqual([])
    const overflow = await page.evaluate(() => {
      const pane = document.querySelector('.content-scroll') || document.scrollingElement
      return pane.scrollWidth - pane.clientWidth
    })
    expect(overflow).toBeLessThanOrEqual(0)
    await shoot(page, 'task-phone-zh')
  })
})

test.describe('task page under classic', () => {
  test.use({ pipelineTheme: 'classic', viewport: { width: 1440, height: 900 } })

  test('test_task_page_classic_draws_nothing_pixel', async ({ page, request }) => {
    const { task } = await seed(request)
    await page.goto(`/tasks/${task.id}`)
    await expect(page.getByTestId('task-facts')).toBeVisible()
    await expect.poll(() => plTheme(page)).toBe('classic')
    await expect(page.locator('[data-pl-glyph]')).toHaveCount(0)
    const audit = await typeAudit(page)
    expect(audit.silkscreen).toBe(0)
    for (const radius of audit.sheets) expect(radius).not.toBe('0px')
    await page.getByTestId('task-schedule-set').click()
    const box = page.getByTestId('task-schedule-editor')
    await expect(box).toBeVisible()
    expect(await box.evaluate(el => getComputedStyle(el).borderRadius)).not.toBe('0px')
    await shoot(page, 'task-classic')
  })
})

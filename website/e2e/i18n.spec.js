import { test, expect } from '@playwright/test'

import { ALL_ROUTES, DOCS_ROUTES, NOT_FOUND_ROUTE, ZH_ROUTES, zhPath } from './routes.js'
import { UI } from '../src/i18n/ui.js'

// F196 — the zh-CN locale. Test titles are the spec's acceptance names.
const HAN = /[一-鿿]/
const PREF_KEY = 'regin-site-locale'
const switcher = (page) => page.locator('.site-header .locale-switch')
const html = (page) => page.locator('html')

test('test_ui_tables_share_keys', () => {
  expect(Object.keys(UI['zh-CN']).sort()).toEqual(Object.keys(UI.en).sort())
  for (const [key, value] of Object.entries(UI['zh-CN'])) expect(value, key).not.toBe('')
})

test('test_zh_home_renders_chinese', async ({ page }) => {
  await page.goto('/zh')
  await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
  await expect(page.locator('#hero-h')).toHaveText(HAN)
  await expect(page).toHaveTitle(UI['zh-CN'].baseTitle)
})

for (const route of ALL_ROUTES) {
  test(`test_every_route_has_zh_twin ${route}`, async ({ page }) => {
    await page.goto(zhPath(route))
    await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
    const heading = route === '/' ? page.locator('#hero-h') : page.locator('.doc-card-title')
    await expect(heading).toHaveText(HAN)
    if (route === NOT_FOUND_ROUTE) await expect(heading).toHaveText(UI['zh-CN'].notFoundTitle)
    else await expect(heading).not.toHaveText(UI['zh-CN'].notFoundTitle)
  })
}

test('test_en_routes_unchanged', async ({ page }) => {
  await page.goto('/pipeline')
  await expect(page).toHaveURL(/\/pipeline$/)
  await expect(html(page)).toHaveAttribute('lang', 'en')
  await expect(page).toHaveTitle('Pipeline · regin')
})

test('test_switcher_keeps_page_and_hash', async ({ page }) => {
  await page.goto('/pipeline#s-loop')
  await switcher(page).getByRole('link', { name: '中文' }).click()
  await expect(page).toHaveURL(/\/zh\/pipeline#s-loop$/)
  await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
  await expect(page.locator('#s-loop')).toBeInViewport()
  expect(await page.evaluate((k) => localStorage.getItem(k), PREF_KEY)).toBe('zh-CN')
})

test('test_switcher_back_to_en', async ({ page }) => {
  await page.goto('/zh/topics/routing')
  await switcher(page).getByRole('link', { name: 'EN' }).click()
  await expect(page).toHaveURL(/\/topics\/routing$/)
  await expect(html(page)).toHaveAttribute('lang', 'en')
  expect(await page.evaluate((k) => localStorage.getItem(k), PREF_KEY)).toBe('en')
})

test('test_switcher_marks_current_locale', async ({ page }) => {
  await page.goto('/zh/cli')
  const current = switcher(page).locator('[aria-current="true"]')
  await expect(current).toHaveText('中文')
  await expect(current).toHaveAttribute('lang', 'zh-CN')
  await expect(switcher(page).getByRole('link', { name: '中文' })).toHaveCount(0)
  const en = switcher(page).getByRole('link', { name: 'EN' })
  await expect(en).toHaveAttribute('href', '/cli')
  await expect(en).toHaveAttribute('hreflang', 'en')
})

test('test_zh_not_found_page', async ({ page }) => {
  await page.goto(`/zh${NOT_FOUND_ROUTE}`)
  await expect(page.locator('h1')).toHaveText(UI['zh-CN'].notFoundTitle)
  await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
  await expect(page).toHaveTitle(`${UI['zh-CN'].notFoundTitle} · regin`)
  await switcher(page).getByRole('link', { name: 'EN' }).click()
  await expect(page).toHaveURL(new RegExp(`${NOT_FOUND_ROUTE}$`))
  await expect(page.locator('h1')).toHaveText('Page not found')
  await expect(html(page)).toHaveAttribute('lang', 'en')
})

test('test_internal_links_keep_locale', async ({ page }) => {
  const internalHrefs = () => page.locator('.docs-content a[href^="/"], .world-map a, .prev-next a')
    .evaluateAll((links) => links.map((a) => a.getAttribute('href')))

  await page.goto('/zh/getting-started')
  for (const href of await internalHrefs()) expect(href).toMatch(/^\/zh(\/|$|#)/)
  await page.locator('.prev-next-card.is-next').click()
  await expect(page).toHaveURL(/\/zh\/pipeline$/)
  await expect(page.locator('.docs-content a[href="/zh/runs"]')).toHaveCount(1)
  for (const href of await internalHrefs()) expect(href).toMatch(/^\/zh(\/|$|#)/)
})

test('test_stored_zh_preference_redirects_once', async ({ page }) => {
  await page.goto('/')
  await page.evaluate((k) => localStorage.setItem(k, 'zh-CN'), PREF_KEY)
  await page.goto('/runs#s-arm-then-launch')
  await expect(page).toHaveURL(/\/zh\/runs#s-arm-then-launch$/)
  await expect(html(page)).toHaveAttribute('lang', 'zh-CN')

  await switcher(page).getByRole('link', { name: 'EN' }).click()
  await expect(page).toHaveURL(/\/runs#s-arm-then-launch$/)
  await page.locator('.world-map a[href="/cli"]').click()
  await expect(page).toHaveURL(/\/cli$/)
  await expect(html(page)).toHaveAttribute('lang', 'en')
})

test('a stored preference that is not a locale is ignored', async ({ page }) => {
  await page.goto('/')
  await page.evaluate((k) => localStorage.setItem(k, 'fr'), PREF_KEY)
  await page.goto('/runs')
  await expect(page).toHaveURL(/\/runs$/)
})

test.describe('browser language zh-CN', () => {
  test.use({ locale: 'zh-CN' })

  test('test_no_preference_no_redirect', async ({ page }) => {
    await page.goto('/')
    expect(await page.evaluate(() => navigator.language)).toBe('zh-CN')
    await expect(page).toHaveURL(/\/$/)
    await expect(html(page)).toHaveAttribute('lang', 'en')
  })
})

for (const route of DOCS_ROUTES) {
  test(`test_section_ids_match_across_locales ${route}`, async ({ page }) => {
    const ids = () => page.locator('.docs-content section[id]').evaluateAll((s) => s.map((el) => el.id))
    await page.goto(route)
    const en = await ids()
    await page.goto(zhPath(route))
    await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
    expect(en.length).toBeGreaterThan(0)
    expect(await ids()).toEqual(en)
  })

  test(`test_zh_docs_lead_is_chinese ${route}`, async ({ page }) => {
    await page.goto(zhPath(route))
    await expect(page.locator('.doc-card-lead')).toHaveText(HAN)
  })
}

test('test_code_blocks_identical_across_locales', async ({ page }) => {
  const pres = () => page.locator('.docs-content pre').allTextContents()
  await page.goto('/getting-started')
  const en = await pres()
  await page.goto('/zh/getting-started')
  await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
  expect(en.length).toBeGreaterThan(0)
  expect(await pres()).toEqual(en)
})

const LOCAL_HOSTS = new Set(['localhost', '127.0.0.1', '[::1]'])
const leavesLocalhost = (url) => {
  const { protocol, hostname } = new URL(url)
  if (['data:', 'blob:', 'about:'].includes(protocol)) return false
  return !LOCAL_HOSTS.has(hostname)
}

for (const route of ZH_ROUTES) {
  test(`test_zh_routes_make_no_third_party_request ${route}`, async ({ page }) => {
    const external = []
    page.on('request', (req) => { if (leavesLocalhost(req.url())) external.push(req.url()) })
    await page.goto(route, { waitUntil: 'networkidle' })
    await page.evaluate(() => { for (const img of document.images) img.loading = 'eager' })
    await page.waitForFunction(() => [...document.images].every((img) => img.complete))
    await page.evaluate(() => document.fonts.ready)
    expect(external).toEqual([])
  })
}

test.describe('390 × 844', () => {
  test.use({ viewport: { width: 390, height: 844 } })

  for (const route of ZH_ROUTES) {
    test(`test_zh_routes_no_horizontal_overflow_mobile ${route}`, async ({ page }) => {
      await page.goto(route)
      await expect(html(page)).toHaveAttribute('lang', 'zh-CN')
      await page.evaluate(() => document.fonts.ready)
      const width = await page.evaluate(() => document.scrollingElement.scrollWidth)
      expect(width).toBeLessThanOrEqual(390)
    })
  }
})

test('switching locale re-types the quest line', async ({ page }) => {
  await page.emulateMedia({ reducedMotion: 'reduce' })
  await page.goto('/pipeline')
  await page.locator('.quest-level').first().press('Enter')
  await expect(page.locator('.quest-line')).not.toHaveText('')
  const en = await page.locator('.quest-line').textContent()
  expect(en).not.toMatch(HAN)
  await switcher(page).getByRole('link', { name: '中文' }).click()
  await expect(page).toHaveURL(/\/zh\/pipeline$/)
  await expect(page.locator('.quest-line')).toHaveText(HAN)
  await expect(page.locator('.quest-line')).not.toHaveText(en)
})

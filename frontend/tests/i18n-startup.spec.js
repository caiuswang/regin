/**
 * Feature #183 S1 — locale resolution at startup, on the public /login page so
 * no auth fixture writes a locale first.
 */
import { test, expect } from '@playwright/test'

async function bootLogin(page, { languages, stored }) {
  await page.addInitScript(({ languages, stored }) => {
    Object.defineProperty(navigator, 'languages', { get: () => languages })
    if (stored !== undefined && !sessionStorage.getItem('locale-seeded')) {
      localStorage.setItem('regin_locale', stored)
      sessionStorage.setItem('locale-seeded', '1')
    }
  }, { languages, stored })
  await page.goto('/login')
  await expect(page.locator('form button[type="submit"]')).toBeVisible()
}

const htmlLang = page => page.evaluate(() => document.documentElement.lang)
const storedLocale = page => page.evaluate(() => localStorage.getItem('regin_locale'))
const submit = page => page.locator('form button[type="submit"]')

test('test_locale_defaults_to_en_without_stored_or_browser_match', async ({ page }) => {
  await bootLogin(page, { languages: ['fr-FR', 'de'] })
  await expect(submit(page)).toHaveText('Sign in')
  expect(await htmlLang(page)).toBe('en')
  expect(await storedLocale(page)).toBeNull()
})

test('test_locale_follows_browser_language_when_not_chosen', async ({ page }) => {
  await bootLogin(page, { languages: ['zh-TW', 'en-US'] })
  await expect(submit(page)).toHaveText('登录')
  expect(await htmlLang(page)).toBe('zh-CN')
  expect(await storedLocale(page)).toBeNull()
})

test('test_stored_locale_wins_over_browser_language', async ({ page }) => {
  await bootLogin(page, { languages: ['zh-CN'], stored: 'en' })
  await expect(submit(page)).toHaveText('Sign in')
  expect(await htmlLang(page)).toBe('en')
})

test('test_invalid_stored_locale_is_ignored', async ({ page }) => {
  await bootLogin(page, { languages: ['en-US'], stored: 'klingon' })
  await expect(submit(page)).toHaveText('Sign in')
  expect(await htmlLang(page)).toBe('en')
})

test('test_login_page_is_localized', async ({ page }) => {
  await bootLogin(page, { languages: ['en-US'], stored: 'zh-CN' })
  await expect(submit(page)).toHaveText('登录')
  await expect(page.getByTestId('locale-switcher')).toBeVisible()
  await expect(page.getByText('用户名', { exact: true })).toBeVisible()
})


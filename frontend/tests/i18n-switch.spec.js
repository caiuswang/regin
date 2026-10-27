/**
 * Feature #183 S1 — UI locale: startup resolution, the switcher, persistence,
 * and the boundaries it must not cross (server prose, output_language).
 */
import { test as base, expect as baseExpect } from '@playwright/test'
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

test.use({ viewport: { width: 1280, height: 900 } })

// Startup cases run on the public /login page, so no fixture writes a locale.
async function bootLogin(page, { languages, stored }) {
  await page.addInitScript(({ languages, stored }) => {
    Object.defineProperty(navigator, 'languages', { get: () => languages })
    if (stored !== undefined && !sessionStorage.getItem('locale-seeded')) {
      localStorage.setItem('regin_locale', stored)
      sessionStorage.setItem('locale-seeded', '1')
    }
  }, { languages, stored })
  await page.goto('/login')
  await baseExpect(page.locator('form button[type="submit"]')).toBeVisible()
}

const htmlLang = page => page.evaluate(() => document.documentElement.lang)
const storedLocale = page => page.evaluate(() => localStorage.getItem('regin_locale'))
const submit = page => page.locator('form button[type="submit"]')

base('test_locale_defaults_to_en_without_stored_or_browser_match', async ({ page }) => {
  await bootLogin(page, { languages: ['fr-FR', 'de'] })
  await baseExpect(submit(page)).toHaveText('Sign in')
  baseExpect(await htmlLang(page)).toBe('en')
  baseExpect(await storedLocale(page)).toBeNull()
})

base('test_locale_follows_browser_language_when_not_chosen', async ({ page }) => {
  await bootLogin(page, { languages: ['zh-TW', 'en-US'] })
  await baseExpect(submit(page)).toHaveText('登录')
  baseExpect(await htmlLang(page)).toBe('zh-CN')
  baseExpect(await storedLocale(page)).toBeNull()
})

base('test_stored_locale_wins_over_browser_language', async ({ page }) => {
  await bootLogin(page, { languages: ['zh-CN'], stored: 'en' })
  await baseExpect(submit(page)).toHaveText('Sign in')
  baseExpect(await htmlLang(page)).toBe('en')
})

base('test_invalid_stored_locale_is_ignored', async ({ page }) => {
  await bootLogin(page, { languages: ['en-US'], stored: 'klingon' })
  await baseExpect(submit(page)).toHaveText('Sign in')
  baseExpect(await htmlLang(page)).toBe('en')
})

base('test_login_page_is_localized', async ({ page }) => {
  await bootLogin(page, { languages: ['en-US'], stored: 'zh-CN' })
  await baseExpect(submit(page)).toHaveText('登录')
  await baseExpect(page.getByTestId('locale-switcher')).toBeVisible()
  await baseExpect(page.getByText('用户名', { exact: true })).toBeVisible()
})

const sidebar = page => page.locator('aside.sidebar')

test('test_switcher_changes_chrome_without_reload_and_persists', async ({ page }) => {
  await page.goto('/overview')
  const settingsLink = sidebar(page).getByRole('button', { name: 'Settings', exact: true })
  await expect(settingsLink).toBeVisible()
  // A full reload would wipe this marker.
  await page.evaluate(() => { window.__noReload = true })

  await sidebar(page).getByTestId('locale-switcher').getByRole('button', { name: '简体中文' }).click()
  await expect(sidebar(page).getByRole('button', { name: '设置', exact: true })).toBeVisible()
  expect(await page.evaluate(() => window.__noReload)).toBe(true)
  expect(await htmlLang(page)).toBe('zh-CN')
  expect(await storedLocale(page)).toBe('zh-CN')

  await page.reload()
  await expect(sidebar(page).getByRole('button', { name: '设置', exact: true })).toBeVisible()
  expect(await htmlLang(page)).toBe('zh-CN')
})

async function client(page) {
  const login = await page.request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })
  const { token } = await login.json()
  const headers = { Authorization: `Bearer ${token}` }
  return async (method, path, data) => {
    const res = await page.request.fetch(`${API_BASE}/api${path}`, { method, headers, data })
    expect(res.ok(), `${method} ${path}: ${await res.text()}`).toBeTruthy()
    return res.json()
  }
}

test('test_switching_locale_keeps_route_and_draft', async ({ page }) => {
  const call = await client(page)
  const created = await call('POST', '/tasks', { title: `i18n draft ${Date.now()}` })
  const taskId = (created.task ?? created).id
  await page.addInitScript(() => localStorage.setItem('regin_editor_mode:compose', 'source'))
  await page.goto(`/tasks/${taskId}`)
  const draft = page.getByTestId('task-comment-draft')
  await draft.fill('draft text')

  const requests = []
  page.on('request', req => { if (req.url().includes('/api/')) requests.push(req.url()) })
  await sidebar(page).getByTestId('locale-switcher').getByRole('button', { name: '简体中文' }).click()
  await expect(sidebar(page).getByRole('button', { name: '设置', exact: true })).toBeVisible()

  expect(new URL(page.url()).pathname).toBe(`/tasks/${taskId}`)
  await expect(draft).toHaveValue('draft text')
  expect(requests).toEqual([])
})

test('test_settings_field_labels_localized_by_stable_key', async ({ page }) => {
  // One field the server sends that no locale has a key for.
  await page.route('**/api/settings/tasks', async route => {
    const res = await route.fetch()
    const body = await res.json()
    body.fields.push({ ...body.fields[0], key: 'made_up_field', label: 'Made-up field' })
    await route.fulfill({ response: res, json: body })
  })
  await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
  await page.goto('/settings?section=tasks')
  await expect(page.getByText('输出语言', { exact: true })).toBeVisible()
  await expect(page.getByText('Output language', { exact: true })).toHaveCount(0)
  await expect(page.getByText('Made-up field', { exact: true })).toBeVisible()
})

test('test_server_error_prose_shown_verbatim', async ({ page }) => {
  await page.route('**/api/settings', route => (route.request().method() === 'POST'
    ? route.fulfill({ status: 400, json: { error: 'task is not armed' } })
    : route.fallback()))
  await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
  await page.goto('/settings')
  await page.getByRole('button', { name: '保存设置' }).first().click()
  await expect(page.getByText('task is not armed', { exact: true })).toBeVisible()
})

test('test_ui_locale_does_not_touch_output_language', async ({ page }) => {
  // f172's spec edits the global output_language in the same suite DB, so the
  // invariant is checked as "switching the UI locale changes nothing", not
  // against a fixed starting value.
  const call = await client(page)
  const created = await call('POST', '/tasks', { title: `i18n lang ${Date.now()}` })
  const taskId = (created.task ?? created).id
  const before = await call('GET', `/tasks/${taskId}/prompt-preview`)

  await page.goto(`/tasks/${taskId}`)
  await sidebar(page).getByTestId('locale-switcher').getByRole('button', { name: '简体中文' }).click()
  await page.getByTestId('launch-prompt').locator('summary').click()
  const after = await call('GET', `/tasks/${taskId}/prompt-preview`)
  await expect(page.getByTestId('launch-prompt-text')).toHaveText(after.prompt)

  expect(after.language_source).toBe(before.language_source)
  expect(after.prompt).toBe(before.prompt)
  if (before.language_source === 'none') expect(after.prompt).not.toContain('<language>')
})

/**
 * Archiving a feature end to end, against the suite's real server: preview,
 * blocked confirm, archive, the default list hiding it, the archive filter and
 * the deep link reaching it, and unarchive bringing it back.
 *
 * No route stubs on purpose — the eligibility rules, the list's `archive=`
 * scope and its hidden count are server facts, and a stub would assert the
 * page against a body the server might not send.
 */
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'
import { openMoreMenu, workbenchPath } from './feature-page.js'

async function apiClient(request) {
  const login = await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })
  const { token } = await login.json()
  const headers = { Authorization: `Bearer ${token}` }
  return {
    post: async (path, data) => {
      const res = await request.post(`${API_BASE}/api${path}`, { headers, data })
      expect(res.ok(), `${path} → ${res.status()}`).toBeTruthy()
      return res.json()
    },
    get: async (path) => (await request.get(`${API_BASE}/api${path}`, { headers })).json(),
  }
}

test('test_feature_archive_ui_flow', async ({ page }) => {
  const api = await apiClient(page.request)
  const tag = `archflow${Date.now()}`
  const shipped = await api.post('/features', { title: `${tag} shipped` })
  await api.post(`/features/${shipped.id}/ship`)
  const building = await api.post('/features', { title: `${tag} building` })

  // A feature still being built: the confirm says it abandons first.
  await page.goto(workbenchPath(building.id))
  await openMoreMenu(page)
  await page.getByTestId('archive-feature').click()
  const dialog = page.getByTestId('feature-archive-dialog')
  await expect(dialog.getByTestId('archive-pane-abandon')).toContainText('abandon it first')
  await expect(dialog.getByTestId('feature-archive-confirm')).toHaveText('Abandon and archive')
  await page.keyboard.press('Escape')
  expect((await api.get(`/features/${building.id}`)).archive_state).toBe('live')

  // The shipped one archives; the page turns read-only and says why.
  await page.goto(workbenchPath(shipped.id))
  await expect(page.getByTestId('reopen-feature')).toBeVisible()
  await openMoreMenu(page)
  await page.getByTestId('archive-feature').click()
  await expect(dialog.getByTestId('feature-archive-counts')).toContainText('0 tasks')
  await expect(dialog.getByTestId('feature-archive-confirm')).toHaveText('Archive')
  await dialog.getByTestId('feature-archive-confirm').click()
  await dialog.getByTestId('cold-archive-close').click()
  await expect(page.getByTestId('feature-archived-banner')).toBeVisible()
  await expect(page.getByTestId('reopen-feature')).toHaveCount(0)
  await expect(page.getByTestId('feature-more')).toHaveCount(0)
  expect((await api.get(`/features/${shipped.id}`)).archive_state).toBe('archived')

  // The default list hides it and says how many it hid; the filter reaches it.
  await page.goto(`/features?q=${tag}`)
  const rows = page.locator('a[href^="/features/"]', { hasText: tag })
  await expect(rows.filter({ hasText: `${tag} building` })).toHaveCount(1)
  await expect(rows.filter({ hasText: `${tag} shipped` })).toHaveCount(0)
  await page.getByTestId('features-archived-hidden').click()
  await expect(page).toHaveURL(/archive=only/)
  await expect(rows.filter({ hasText: `${tag} shipped` })).toHaveCount(1)
  await expect(rows.filter({ hasText: `${tag} building` })).toHaveCount(0)
  await expect(page.getByTestId('feature-archived-chip')).toHaveCount(1)

  // The original link still opens it; unarchive returns it to the working set.
  await rows.filter({ hasText: `${tag} shipped` }).click()
  await expect(page).toHaveURL(new RegExp(`/features/${shipped.id}$`))
  await page.getByTestId('feature-unarchive').click()
  await expect(page.getByTestId('feature-archived-banner')).toHaveCount(0)
  await page.goto(workbenchPath(shipped.id))
  await expect(page.getByTestId('reopen-feature')).toBeVisible()
  await expect(page.getByTestId('feature-more')).toBeVisible()
  expect((await api.get(`/features/${shipped.id}`)).archive_state).toBe('live')

  await page.goto(`/features?q=${tag}`)
  await expect(rows.filter({ hasText: `${tag} shipped` })).toHaveCount(1)
  await expect(page.getByTestId('features-archived-hidden')).toHaveCount(0)
  await expect(page.getByTestId('feature-archived-chip')).toHaveCount(0)
})

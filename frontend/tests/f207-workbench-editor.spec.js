// Feature #207 S2 — the Workbench tab on /projects/:id, and R4: a viewer's
// explicit theme outranks the project's default, which outranks regin's.
import { test, expect } from './auth-fixture.js'
import { API_BASE } from './helpers/api-base.js'
import { TEST_USER } from '../e2e-env.js'
import { registerFixtureRepo } from './helpers/fixtureRepo.js'

// No stored preference: R4 is about what a viewer who never picked sees.
test.use({ pipelineTheme: null })

async function authHeaders(request) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  return { Authorization: `Bearer ${token}` }
}

async function putLayout(request, project, layout) {
  const res = await request.put(`${API_BASE}/api/workbench/layout?project=${project}`, {
    headers: await authHeaders(request), data: { layout },
  })
  expect(res.ok(), await res.text()).toBeTruthy()
}

async function storedLayout(request, project) {
  const res = await request.get(`${API_BASE}/api/workbench/layout?project=${project}`, {
    headers: await authHeaders(request),
  })
  return res.json()
}

const plTheme = page => page.evaluate(() => document.documentElement.getAttribute('data-pl-theme'))

// Every value <html data-pl-theme> takes, from the first paint on.
async function recordThemes(page) {
  await page.addInitScript(() => {
    window.__plThemes = []
    new MutationObserver((records) => {
      for (const r of records) {
        if (r.target !== document.documentElement) continue
        const v = r.target.getAttribute('data-pl-theme')
        if (v && window.__plThemes.at(-1) !== v) window.__plThemes.push(v)
      }
    }).observe(document, { attributes: true, subtree: true, attributeFilter: ['data-pl-theme'] })
  })
}

test('test_theme_resolution_order', async ({ page, request, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-theme-', () => {})
  await putLayout(request, project, { schema: 'workbench-layout/v1', slots: {}, theme: 'classic' })
  await recordThemes(page)

  await page.goto(`/overview?project=${project}`)
  await expect(page.getByTestId('overview')).toBeVisible()
  await expect.poll(() => plTheme(page)).toBe('classic')
  // The project default applies from the first paint: the shell never shows
  // regin's default first and then swaps.
  expect(await page.evaluate(() => window.__plThemes)).toEqual(['classic'])
  expect(await page.evaluate(() => localStorage.getItem('regin_pipeline_theme'))).toBeNull()

  await page.getByTestId('pipeline-theme-switch').click()
  await page.getByRole('option', { name: 'Pixel' }).click()
  await expect.poll(() => plTheme(page)).toBe('pixel')
  await page.reload()
  await expect(page.getByTestId('overview')).toBeVisible()
  await expect.poll(() => plTheme(page)).toBe('pixel')
  expect(await page.evaluate(() => localStorage.getItem('regin_pipeline_theme'))).toBe('pixel')
})

test('a project with no theme renders regin\'s default', async ({ page, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-notheme-', () => {})
  await page.goto(`/overview?project=${project}`)
  await expect(page.getByTestId('overview')).toBeVisible()
  await expect.poll(() => plTheme(page)).toBe('pixel')
})

test('the Workbench tab hides, reorders, opens, sets a theme and resets', async ({ page, request, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-editor-', () => {})
  await page.goto(`/projects/${project}`)
  await page.getByTestId('project-tab-workbench').click()
  await expect(page).toHaveURL(/tab=workbench/)
  const editor = page.getByTestId('workbench-editor')
  await expect(editor).toBeVisible()
  await expect(page.getByTestId('wb-version')).toHaveText('no saved layout')
  await expect(page.getByTestId('wb-slot-feature-section-state')).toHaveText('inherited')
  await expect(page.getByTestId('wb-save')).toBeDisabled()

  await page.getByTestId('wb-shown-feature-section-core.branch').locator('input').uncheck()
  await page.getByTestId('wb-up-feature-section-core.defects').click()
  await page.getByTestId('wb-open-feature-section-core.spec').locator('input').check()
  await page.getByTestId('wb-theme').click()
  await page.getByRole('option', { name: 'Classic' }).click()
  await expect(page.getByTestId('wb-slot-feature-section-state')).toHaveText('customized')
  await page.getByTestId('wb-save').click()
  await expect(page.getByTestId('wb-version')).toHaveText('saved layout · v1')

  const saved = await storedLayout(request, project)
  const section = saved.layout.slots['feature.section']
  expect(section.hidden).toEqual(['core.branch'])
  expect(section.order.indexOf('core.defects')).toBeLessThan(section.order.indexOf('core.branch'))
  expect(section.open.sort()).toEqual(['core.defects', 'core.spec', 'core.tasks'])
  expect(Object.keys(saved.layout.slots)).toEqual(['feature.section'])
  expect(saved.layout.theme).toBe('classic')
  expect(saved.effective.slots['feature.section'].order).not.toContain('core.branch')
  // The project page is themed with the shell, so its own default applies here.
  await expect.poll(() => plTheme(page)).toBe('classic')

  await page.reload()
  await expect(page.getByTestId('wb-shown-feature-section-core.branch').locator('input')).not.toBeChecked()
  await expect(page.getByTestId('wb-slot-nav-state')).toHaveText('inherited')

  await page.getByTestId('wb-reset').click()
  await page.getByRole('alertdialog').getByRole('button', { name: 'Reset to global' }).click()
  await expect(page.getByTestId('wb-version')).toHaveText('no saved layout')
  await expect(page.getByTestId('wb-shown-feature-section-core.branch').locator('input')).toBeChecked()
  expect((await storedLayout(request, project)).layout).toBeNull()
})

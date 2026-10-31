/**
 * Feature #193 S2 — prompts come in locales, edited per locale in the
 * template editor and pinned per project on its settings page.
 */
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'
import { registerFixtureRepo } from './helpers/fixtureRepo.js'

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

const LAUNCH = '/prompt-templates/task-run-launch'

test('test_locale_save_validates_and_reset_is_per_locale', async ({ page }) => {
  const call = await client(page)
  const enBefore = (await call('GET', LAUNCH)).template.body
  const zhDefault = (await call('GET', `${LAUNCH}?locale=zh-CN`)).template
  expect(zhDefault.body_source).toBe('default')

  await page.goto('/prompt-templates?surface=task-run-launch')
  const tabs = page.getByTestId('prompt-locale-tabs')
  await tabs.getByRole('tab', { name: '简体中文' }).click()
  const body = page.getByTestId('prompt-skeleton-body')
  await expect(body).toHaveValue(zhDefault.body)
  await expect(page.getByTestId('prompt-locale-default')).toBeVisible()

  await body.fill(zhDefault.body.replace('{{finish}}', ''))
  await page.getByTestId('prompt-skeleton-save').click()
  await expect(page.getByTestId('prompt-skeleton-error')).toContainText('{{finish}}')
  expect((await call('GET', `${LAUNCH}?locale=zh-CN`)).template.body_source).toBe('default')

  // The zh-CN launch body is global and other specs render zh-CN runs in
  // parallel: the edit appends a block that renders empty for a task that is
  // not a spec step, so a run mid-way through this test reads the same prompt.
  const edited = `${zhDefault.body}{{spec}}`
  await body.fill(edited)
  await page.getByTestId('prompt-skeleton-save').click()
  await expect(body).toHaveCount(0)
  const stored = (await call('GET', `${LAUNCH}?locale=zh-CN`)).template
  expect([stored.body_source, stored.body]).toEqual(['stored', edited])

  await page.goto('/prompt-templates?surface=task-run-launch&locale=zh-CN')
  await expect(tabs.getByRole('tab', { name: '简体中文' })).toHaveAttribute('data-state', 'active')
  await expect(body).toHaveValue(edited)
  await page.getByTestId('prompt-locale-reset').click()
  await page.getByRole('alertdialog').locator('.cd-foot button').last().click()
  await expect(body).toHaveValue(zhDefault.body)
  await expect(page.getByTestId('prompt-locale-default')).toBeVisible()

  expect((await call('GET', `${LAUNCH}?locale=zh-CN`)).template.body_source).toBe('default')
  expect((await call('GET', LAUNCH)).template.body).toBe(enBefore)
  await tabs.getByRole('tab', { name: 'English' }).click()
  await expect(body).toHaveValue(enBefore)
})

test('test_project_prompt_locale_select', async ({ page, playwright }) => {
  const call = await client(page)
  const project = await registerFixtureRepo(playwright, 'f193-locale-', () => {})
  await call('PATCH', `/projects/${project}/output-language`, { output_language: '简体中文' })
  const created = await call('POST', '/tasks', { title: 'say hello', project_id: project })
  const taskId = (created.task ?? created).id

  await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
  await page.goto(`/projects/${project}`)
  const select = page.getByTestId('project-prompt-locale-select')
  await expect(select).toContainText('跟随输出语言（当前推断：简体中文）')
  await expect(page.getByTestId('project-task-prompts-locale')).toContainText('简体中文')
  await expect(page.getByTestId('project-task-prompt-task-run-finish')).toBeVisible()

  await select.click()
  await page.getByRole('option', { name: 'English' }).click()
  await page.getByTestId('project-prompt-locale-save').click()
  await expect(page.getByTestId('project-prompt-locale-save')).toBeDisabled()
  await expect(page.getByTestId('project-task-prompts-locale')).toContainText('English')

  expect((await call('GET', `/projects/${project}/prompt-locale`)).prompt_locale).toBe('en')
  const preview = await call('GET', `/tasks/${taskId}/prompt-preview`)
  expect([preview.locale, preview.locale_source]).toEqual(['en', 'project'])

  const link = page.getByTestId('project-task-prompt-task-run-finish').getByRole('link')
  await expect(link).toHaveAttribute('href', /surface=task-run-finish&locale=en/)
})

test('test_locale_drafts_survive_another_locales_reset', async ({ page }) => {
  await page.goto('/prompt-templates?surface=task-run-finish')
  const tabs = page.getByTestId('prompt-locale-tabs')
  const body = page.getByTestId('prompt-skeleton-body')
  await expect(body).not.toHaveValue('')
  const enDraft = `${await body.inputValue()}\nunsaved en edit`
  await body.fill(enDraft)

  await tabs.getByRole('tab', { name: '简体中文' }).click()
  await expect(page.getByTestId('prompt-locale-default')).toBeVisible()
  await page.getByTestId('prompt-locale-reset').click()
  await page.getByRole('alertdialog').locator('.cd-foot button').last().click()
  await expect(page.getByRole('alertdialog')).toHaveCount(0)

  await tabs.getByRole('tab', { name: 'English' }).click()
  await expect(body).toHaveValue(enDraft)
})

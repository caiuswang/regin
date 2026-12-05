// Feature #207 S5 — the sample extension end to end, and its data
// contributions (R2): installed with the CLI, enabled for one project, a note
// typed on the overview survives a reload and shows in that project's
// feature section; its preset, stage template and theme apply through the UI.
import { execFileSync } from 'node:child_process'
import { rmSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { test, expect } from './auth-fixture.js'
import { API_BASE } from './helpers/api-base.js'
import { registerFixtureRepo } from './helpers/fixtureRepo.js'
import { SCRATCH_DIR, TEST_USER } from '../e2e-env.js'

const ROOT = resolve(import.meta.dirname, '..', '..')
const SAMPLE = join(ROOT, 'example', 'extensions', 'project-notes')
const INSTALLED = join(SCRATCH_DIR, 'data', 'extensions', 'project-notes')

// The workers inherit the suite's scratch env, so the CLI writes where the
// server reads.
const regin = (...args) => execFileSync(join(ROOT, '.venv/bin/python'), [join(ROOT, 'cli/regin.py'), ...args],
  { encoding: 'utf8' })

test.describe.configure({ mode: 'serial' })

test.beforeAll(() => {
  rmSync(INSTALLED, { recursive: true, force: true })
  expect(regin('extension', 'install', SAMPLE)).toContain('installed project-notes')
})

test.afterAll(() => rmSync(INSTALLED, { recursive: true, force: true }))

async function api(request, method, path, data) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  const res = await request.fetch(`${API_BASE}/api${path}`, { method, data, headers: { Authorization: `Bearer ${token}` } })
  expect(res.ok(), `${method} ${path}: ${await res.text()}`).toBeTruthy()
  return res.json()
}

async function setup(request, playwright, prefix) {
  const project = await registerFixtureRepo(playwright, prefix, () => {})
  regin('extension', 'enable', 'project-notes', '--project', String(project))
  const feature = await api(request, 'POST', '/features', { title: `notes ${prefix}${Date.now()}`, project_id: project })
  return { project, feature: feature.id }
}

test('test_project_notes_sample_e2e', async ({ page, request, playwright }) => {
  const { project, feature } = await setup(request, playwright, 'f207-notes-')
  const note = `Ship notes ${Date.now()}`

  await page.goto(`/overview?project=${project}`)
  const panel = page.getByTestId('project-notes-panel')
  await expect(panel).toBeVisible()
  await panel.getByTestId('project-notes-input').fill(`**${note}**`)
  await panel.getByTestId('project-notes-save').click()
  await expect(panel.getByTestId('project-notes-save')).toBeDisabled()

  await page.reload()
  await expect(page.getByTestId('project-notes-panel').locator('strong')).toHaveText(note)
  await expect(page.getByTestId('project-notes-input')).toHaveValue(`**${note}**`)

  // The feature page carries no ?project=, so the section must read the
  // feature's project, not the shell's scope.
  await page.goto(`/features/${feature}/workbench`)
  const section = page.locator('[data-contribution="project-notes.section"]')
  const toggle = page.getByTestId('wb-toggle-project-notes.section')
  await expect(toggle).toBeVisible()
  if (!(await section.isVisible())) await toggle.click()
  await expect(section.getByTestId('project-notes-section').locator('strong')).toHaveText(note)
})

test('the sample preset, stage template and theme apply as copies', async ({ page, request, playwright }) => {
  const { project } = await setup(request, playwright, 'f207-notes-data-')

  await page.goto(`/projects/${project}?tab=workbench`)
  const presets = page.getByTestId('apply-preset')
  await expect(presets).toContainText('Notes first')
  await presets.getByTestId('apply-template').click()
  await page.getByRole('alertdialog').getByRole('button').last().click()
  await expect.poll(async () => (await api(request, 'GET', `/workbench/layout?project=${project}`)).layout?.slots?.['overview.panel']?.order)
    .toEqual(['project-notes.panel'])

  await page.goto(`/projects/${project}`)
  const templates = page.getByTestId('apply-stage-template')
  await expect(templates).toContainText('Design review')
  await templates.getByTestId('apply-template').click()
  await expect(page.locator('[data-stage-key="design-review"]')).toBeVisible()
  const stages = await api(request, 'GET', `/projects/${project}/stages`)
  const stage = stages.stages.find(s => s.key === 'design-review')
  expect(stage.role).toBe('spec')
  expect(stage.prompt_body).toContain('Review the design of {{feature_named}}')

  // The theme joins the picker of a project the extension renders on.
  await page.goto(`/overview?project=${project}`)
  await page.getByTestId('pipeline-theme-switch').click()
  await page.getByRole('option', { name: 'Paper' }).click()
  await expect(page.locator('html')).toHaveAttribute('data-pl-theme', 'project-notes.paper')
  await expect(page.locator('style[data-ext-theme="project-notes.paper"]')).toHaveCount(1)

  // On a project where it is off, the stored pick falls back to classic (R4).
  const other = await registerFixtureRepo(playwright, 'f207-notes-off-', () => {})
  await page.goto(`/overview?project=${other}`)
  await expect(page.locator('html')).toHaveAttribute('data-pl-theme', 'classic')
  await page.evaluate(() => localStorage.removeItem('regin_pipeline_theme'))
})

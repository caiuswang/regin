// Feature #207 S4 — the extension runtime: ExtensionContext v1, the error
// boundary (R5), `?safe=1` (I3), `/x/` pages and palette commands.
import { mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test, expect } from './auth-fixture.js'
import { API_BASE } from './helpers/api-base.js'
import { registerFixtureRepo } from './helpers/fixtureRepo.js'
import { SCRATCH_DIR, TEST_USER } from '../e2e-env.js'

// The user location: an extension placed here starts trusted.
const ROOT = join(SCRATCH_DIR, 'data', 'extensions')

function writeExtension(id, manifest, main) {
  const dir = join(ROOT, id)
  mkdirSync(dir, { recursive: true })
  writeFileSync(join(dir, 'regin-extension.yaml'), [
    'schema: workbench-extension/v1', `id: ${id}`, `name: ${id}`, 'version: 0.1.0', 'api: 1',
    'entry: main.js', ...manifest, '',
  ].join('\n'))
  writeFileSync(join(dir, 'main.js'), main)
}

// Per worker: every worker runs beforeAll/afterAll, and one worker's afterAll
// must not delete the folders another is still rendering.
let BOOM = 'e2e-boom'
let OK = 'e2e-ok'

test.beforeAll(({}, testInfo) => {
  BOOM = `e2e-boom-w${testInfo.workerIndex}`
  OK = `e2e-ok-w${testInfo.workerIndex}`
  writeExtension(BOOM, [
    'contributes:',
    '  surfaces:',
    '    - {key: panel, slot: overview.panel, title: Boom, export: Panel}',
  ], 'export function activate() { throw new Error("kaboom") }\n')
  writeExtension(OK, [
    'contributes:',
    '  surfaces:',
    '    - {key: good, slot: overview.panel, title: Good, export: Good}',
    '    - {key: crash, slot: overview.panel, title: Crash, export: Crash}',
    '    - {key: board, slot: page, title: Board, export: Board}',
    '  commands:',
    '    - {key: hello, title: Say hello from e2e, export: hello}',
  ], `
let host
export function activate(ctx) {
  host = ctx
  const { h, ref, onMounted } = ctx.vue
  ctx.register.surface('good', {
    setup() {
      const text = ref('…')
      onMounted(async () => {
        await ctx.storage.set('draft', 'stored-' + ctx.project.value.id)
        const me = await ctx.api.get('/auth/me')
        text.value = (await ctx.storage.get('draft')) + ' by ' + (me.user?.username || me.username)
      })
      return () => h('p', { 'data-testid': 'ext-good' }, text.value)
    },
  })
  ctx.register.surface('crash', { render() { throw new Error('render blew up') } })
  ctx.register.surface('undeclared', { render: () => h('p', 'never') })
  ctx.register.command('hello', () => { window.__extHello = (window.__extHello || 0) + 1 })
}
export const Board = {
  setup: () => () => host.vue.h('p', { 'data-testid': 'ext-board' }, 'board on ' + host.project.value.id),
}
`)
})

test.afterAll(() => {
  rmSync(join(ROOT, BOOM), { recursive: true, force: true })
  rmSync(join(ROOT, OK), { recursive: true, force: true })
})

async function enableFor(request, project, ...ids) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  for (const id of ids) {
    const res = await request.post(`${API_BASE}/api/extensions/${id}/enable`, {
      headers: { Authorization: `Bearer ${token}` }, data: { project },
    })
    expect(res.ok(), await res.text()).toBeTruthy()
  }
}

const CORE_PANELS = ['features-in-flight', 'run-next']

test('test_failing_extension_renders_error_card', async ({ page, request, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-boom-', () => {})
  await enableFor(request, project, BOOM, OK)
  const warnings = []
  page.on('console', m => { if (m.type() === 'warning') warnings.push(m.text()) })

  await page.goto(`/overview?project=${project}`)
  const boom = page.locator(`[data-contribution="${BOOM}.panel"]`)
  await expect(boom.getByTestId('extension-failed')).toHaveText(`Extension ${BOOM} failed: kaboom`)
  // A component that throws while rendering is replaced by the same card,
  // and only that surface is.
  await expect(page.locator(`[data-contribution="${OK}.crash"]`).getByTestId('extension-failed'))
    .toContainText(`Extension ${OK} failed: render blew up`)
  // ctx.storage is per project; ctx.api carries the viewer's token.
  await expect(page.getByTestId('ext-good')).toHaveText(`stored-${project} by ${TEST_USER.username}`)
  for (const id of CORE_PANELS) await expect(page.getByTestId(id)).toBeVisible()
  expect(warnings.some(w => w.includes('register.surface(undeclared)'))).toBeTruthy()
})

test('test_safe_mode_loads_no_extension_files', async ({ page, request, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-safe-', () => {})
  await enableFor(request, project, OK)
  const fetched = []
  page.on('request', (r) => { if (r.url().includes('/api/extensions/') && r.url().includes('/files/')) fetched.push(r.url()) })

  await page.goto(`/overview?project=${project}`)
  await expect(page.getByTestId('ext-good')).toBeVisible()
  expect(fetched.length).toBeGreaterThan(0)

  fetched.length = 0
  await page.goto(`/overview?project=${project}&safe=1`)
  await expect(page.getByTestId('safe-mode-bar')).toBeVisible()
  for (const id of CORE_PANELS) await expect(page.getByTestId(id)).toBeVisible()
  await expect(page.getByTestId('extension-surface')).toHaveCount(0)
  // Navigating inside the page keeps it safe: the mode is the page load's.
  await page.goto(`/x/${OK}/board?project=${project}&safe=1`)
  await expect(page.getByTestId('extension-page')).toContainText(`belongs to extension ${OK}`)
  expect(fetched).toEqual([])
})

test('an extension page renders at /x/ and a command runs from the palette', async ({ page, request, playwright }) => {
  const project = await registerFixtureRepo(playwright, 'f207-page-', () => {})
  await enableFor(request, project, OK)

  await page.goto(`/overview?project=${project}`)
  await expect(page.getByTestId('ext-good')).toBeVisible()
  await page.keyboard.press('ControlOrMeta+k')
  await page.keyboard.type('say hello')
  const row = page.locator('[data-kind="command"]').getByText('Say hello from e2e')
  // ↵ opens the active row, and the cursor waits for every kind to answer.
  await expect(page.locator('[data-kind="command"] .is-active')).toContainText('Say hello from e2e')
  await page.keyboard.press('Enter')
  await expect.poll(() => page.evaluate(() => window.__extHello)).toBe(1)

  await page.goto(`/x/${OK}/board?project=${project}`)
  await expect(page.getByTestId('extension-page').locator('.page-title')).toHaveText('Board')
  await expect(page.getByTestId('ext-board')).toHaveText(`board on ${project}`)
  await page.goto(`/x/${OK}/nope?project=${project}`)
  await expect(page.getByTestId('extension-page')).toContainText(`No extension page ${OK}/nope.`)
})

test('code loaded for one project does not render on a project where it is off', async ({ page, request, playwright }) => {
  const on = await registerFixtureRepo(playwright, 'f207-on-', () => {})
  const off = await registerFixtureRepo(playwright, 'f207-off-', () => {})
  await enableFor(request, on, OK)

  await page.goto(`/overview?project=${on}`)
  await expect(page.getByTestId('ext-good')).toBeVisible()
  // In-page navigation: the entry stays imported, so only R1 can hide it.
  await page.evaluate((url) => {
    window.history.pushState({}, '', url)
    window.dispatchEvent(new PopStateEvent('popstate'))
  }, `/x/${OK}/board?project=${off}`)
  await expect(page.getByTestId('extension-page')).toContainText(`No extension page ${OK}/board.`)
  await expect(page.getByTestId('ext-board')).toHaveCount(0)

  await page.keyboard.press('ControlOrMeta+k')
  await page.keyboard.type('Say hello from e2e')
  await expect(page.getByTestId('search-listbox').or(page.locator('#search-listbox'))).toBeVisible()
  await expect(page.locator('[data-kind="command"]')).toHaveCount(0)
})

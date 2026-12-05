import { mkdirSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { test, expect } from './auth-fixture.js'
import { SCRATCH_DIR } from '../e2e-env.js'

// Discovery reads the folders on every request, so writing one into the
// scratch server's user location is all an install takes.
const ROOT = join(SCRATCH_DIR, 'data', 'extensions')

function writeExtension(id, manifest) {
  const dir = join(ROOT, id)
  mkdirSync(dir, { recursive: true })
  writeFileSync(join(dir, 'regin-extension.yaml'), manifest)
  writeFileSync(join(dir, 'main.js'), 'export function activate() {}\n')
}

test.beforeAll(() => {
  writeExtension('e2e-board', [
    'schema: workbench-extension/v1', 'id: e2e-board', 'name: E2E Board',
    'version: 0.1.0', 'api: 1', 'entry: main.js', '',
  ].join('\n'))
  writeExtension('e2e-broken', [
    'schema: workbench-extension/v1', 'id: e2e-broken', 'name: Broken',
    'version: 0.1.0', 'api: 2', '',
  ].join('\n'))
})

test.afterAll(() => {
  rmSync(join(ROOT, 'e2e-board'), { recursive: true, force: true })
  rmSync(join(ROOT, 'e2e-broken'), { recursive: true, force: true })
})

test('Settings → Extensions lists, flags invalid, and enables for all projects', async ({ page }) => {
  const errors = []
  page.on('pageerror', e => errors.push(String(e)))
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text()) })

  await page.goto('/settings?section=extensions')
  const board = page.getByTestId('extension-row-e2e-board')
  await expect(board).toContainText('E2E Board')
  await expect(board).toContainText('trusted')
  await expect(board).toContainText('user')

  const broken = page.getByTestId('extension-row-e2e-broken')
  await expect(broken).toContainText('invalid')
  await expect(broken.getByRole('alert')).toContainText('api 2 is incompatible')
  await expect(broken.getByRole('button')).toHaveCount(0)

  await board.getByTestId('enable-e2e-board').click()
  await expect(board).toContainText('All projects: on')
  expect(errors).toEqual([])
})

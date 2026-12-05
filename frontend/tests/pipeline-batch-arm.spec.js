import { test, expect } from './auth-fixture.js'
import { workbenchPath } from './feature-page.js'

const FID = 242
const fields = ['model', 'permission_mode', 'effort']
const provider = (id, display_name, model) => ({
  id, display_name, binary: id, available: true,
  launch_modes: ['sdk', 'tmux'], fields: { sdk: fields, tmux: fields },
  labels: { sdk: 'SDK', tmux: 'tmux' },
  models: [{ id: model, label: model, efforts: ['low', 'medium', 'high'], default_effort: 'high' }],
  default_model: model, permission_modes: ['default', 'acceptEdits'], default_permission_mode: 'default',
})
const options = {
  enabled: true, providers: [provider('claude', 'Claude Code', 'opus'), provider('kimi', 'Kimi Code', 'k3')],
  cwds: ['/repo/a', '/repo/b'], workspaces: [], detached_detail: '',
}
const task = (id, params = {}, extra = {}) => ({
  id, title: `Batch task ${id}`, body: '', status: 'idea', action: 'arm', menu: ['arm', 'deps'],
  source: 'web', kind: 'task', tags: [], links: [], priority: 'none', priority_rank: 4,
  project_id: null, feature_id: FID, attachments: [], run_count: 0,
  created_at: '2026-09-14 10:00:00', updated_at: '2026-09-14 10:00:00',
  armed: { id: id + 1000, autorun: false, params: {
    provider: 'claude', model: 'opus', effort: 'low', permission_mode: '', launch: 'sdk',
    one_shot: true, cwd: '/repo/a', ...params,
  } }, ...extra,
})
const ledger = {
  id: FID, title: 'Batch configuration', origin: 'native', project_id: null, body: '## Intent\nBatch arming',
  external_ref: null, external_url: null, synced_at: null, stage_live: true,
  stage: { stage: 'building', blurb: 'being built', rounds: 1, open_defects: 0, escapes: 0 },
  cost: { usd: 0, sessions: 0, recalled: 0, shared: 0, gaps: {} },
  work_time: { active_work_ms: 0, gaps: {} }, tokens: { input: 0, output: 0 },
  sessions: { rows: [], gaps: {} }, defects: { open: 0, total: 0, escapes: 0 },
  coverage: { declared_sessions: 0, all_sessions: 0, declared_usd: 0, all_usd: 0 },
}

async function setup(page, tasks, { skills, launchOptions, projects = [] } = {}) {
  const posted = []
  const errors = []
  page.on('pageerror', e => errors.push(e.message))
  await page.route(/\/api\/features\/242$/, route => route.fulfill({ json: ledger }))
  await page.route('**/api/features/242/branches', route => route.fulfill({ json: { integration: null } }))
  await page.route('**/api/tasks?**', route => route.fulfill({ json: { items: tasks, next_cursor: null } }))
  await page.route('**/api/defects?feature_id=*', route => route.fulfill({ json: { items: [] } }))
  await page.route('**/api/repos*', route => route.fulfill({ json: { repos: projects } }))
  await page.route(/\/api\/tasks\/\d+\/arm-proposal$/, route =>
    route.fulfill({ status: 404, json: { error: 'not a slice' } }))
  await page.route(/\/api\/tasks\/\d+\/runs$/, route => route.fulfill({ json: { runs: [] } }))
  await page.route('**/api/agent-runs/launch-options', launchOptions || (route => route.fulfill({ json: options })))
  await page.route('**/api/agent-runs/skill-options*', skills || (route => route.fulfill({ json: { skills: [] } })))
  await page.route(/\/api\/tasks\/\d+\/arm$/, route => {
    posted.push({ id: Number(route.request().url().match(/tasks\/(\d+)/)[1]), body: route.request().postDataJSON() })
    return route.fulfill({ json: { ok: true } })
  })
  await page.goto(workbenchPath(FID))
  return { posted, errors }
}

async function openBatch(page, ids) {
  for (const id of ids) await page.getByTestId(`feature-task-pick-${id}`).click()
  await page.getByTestId('feature-task-bulk-arm').click()
  await expect(page.getByTestId('batch-arm')).toBeVisible()
}
async function pick(page, testid, name) {
  await page.getByTestId(testid).click()
  await page.getByRole('option', { name, exact: true }).click()
}

const targets = () => [
  task(71, { worktree: { branch: 'feature/first', base: 'first-base' } }),
  task(72, { cwd: '/repo/b', effort: 'medium', worktree: { branch: 'feature/second', base: 'second-base' } }),
]

test('test_feature_batch_arm_uses_one_configuration_and_preserves_targets', async ({ page }) => {
  const tasks = [...targets(), task(73, {}, { status: 'running', action: 'watch', menu: [] })]
  const { posted, errors } = await setup(page, tasks)
  await openBatch(page, [71, 72, 73])
  await expect(page.getByTestId('batch-arm')).toContainText('73')
  await expect(page.getByTestId('batch-arm-row-71')).toBeVisible()
  await expect(page.getByTestId('batch-arm-row-72')).toBeVisible()
  await expect(page.getByTestId('batch-arm-effort')).toContainText('Mixed')
  await pick(page, 'batch-arm-provider', 'Kimi Code')
  await pick(page, 'batch-arm-model', 'k3')
  await pick(page, 'batch-arm-effort', 'medium')
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(2)
  expect(posted.map(p => p.id).sort()).toEqual([71, 72])
  for (const p of posted) expect(p.body).toMatchObject({ provider: 'kimi', model: 'k3', effort: 'medium' })
  expect(posted.find(p => p.id === 71).body).toMatchObject({ cwd: '/repo/a', worktree: { branch: 'feature/first', base: 'first-base' } })
  expect(posted.find(p => p.id === 72).body).toMatchObject({ cwd: '/repo/b', worktree: { branch: 'feature/second', base: 'second-base' } })
  await expect(page.getByTestId('batch-arm')).toHaveCount(0)
  await expect(page.getByTestId('task-arm')).toHaveCount(0)
  expect(errors).toEqual([])
})

test('test_feature_batch_partial_results_are_retryable_by_task_id', async ({ page }) => {
  const { errors } = await setup(page, targets())
  const posted = []
  await page.route(/\/api\/tasks\/\d+\/arm$/, route => {
    const id = Number(route.request().url().match(/tasks\/(\d+)/)[1])
    posted.push({ id, body: route.request().postDataJSON() })
    return route.fulfill({ json: id === 72 && posted.filter(p => p.id === 72).length === 1
      ? { ok: false, msg: 'Task changed state' } : { ok: true } })
  })
  await openBatch(page, [71, 72])
  await page.getByTestId('batch-arm-submit').click()
  await expect(page.getByTestId('batch-arm-row-71')).toHaveCount(0)
  await expect(page.getByTestId('batch-arm-row-72')).toContainText('Task changed state')
  await expect(page.getByTestId('feature-task-pick-71').locator('input')).not.toBeChecked()
  await expect(page.getByTestId('feature-task-pick-72').locator('input')).toBeChecked()
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(3)
  expect(posted.map(p => p.id)).toEqual([71, 72, 72])
  expect(posted[2].body).toEqual(posted[1].body)
  await expect(page.getByTestId('batch-arm')).toHaveCount(0)
  expect(errors).toEqual([])
})

test('test_arm_preferences_preserve_effort_and_launch_with_safe_precedence', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('regin.tasks.arm.last', JSON.stringify({
    provider: 'claude', model: 'opus', effort: 'medium', permission_mode: '', launch: 'tmux',
    skills: [], skillArgs: '', auto_close: false, cwd: '/repo/b',
    worktreeBranch: 'never-copy', autorun: true,
  })))
  const tasks = [task(71, {}, { armed: null, project_id: 9 }), task(72, { effort: 'low', launch: 'sdk', one_shot: true })]
  const { posted, errors } = await setup(page, tasks, { projects: [{ id: 9, name: 'A', path: '/repo/a' }] })
  await page.route('**/api/tasks/71/arm-proposal', route => route.fulfill({ json: { branch: 'proposal-branch', base: 'proposal-base' } }))
  await openBatch(page, [71, 72])
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(2)
  expect(posted.find(p => p.id === 71).body).toMatchObject({
    cwd: '/repo/a', effort: 'medium', launch: 'tmux', permission_mode: '', one_shot: false,
    autorun: false, worktree: { branch: 'proposal-branch', base: 'proposal-base' },
  })
  expect(posted.find(p => p.id === 72).body).toMatchObject({ effort: 'low', launch: 'sdk', one_shot: true })
  const stored = await page.evaluate(() => JSON.parse(localStorage.getItem('regin.tasks.arm.last')))
  expect(stored.effort).toBe('medium')
  expect(stored.launch).toBe('tmux')
  expect(errors).toEqual([])
})

test('test_arm_submit_waits_for_current_options_and_skill_validation', async ({ page }) => {
  const pendingSkills = []
  let resolveOptions
  const optionsRequested = new Promise(resolve => { resolveOptions = resolve })
  const { posted, errors } = await setup(page, [task(71)], {
    launchOptions: route => { resolveOptions(route) },
    skills: route => { pendingSkills.push(route) },
  })
  await openBatch(page, [71])
  const launchRoute = await optionsRequested
  await expect(page.getByTestId('batch-arm-submit')).toBeDisabled()
  await launchRoute.fulfill({ json: options })
  await expect.poll(() => pendingSkills.length).toBeGreaterThan(0)
  await expect(page.getByTestId('batch-arm-submit')).toBeDisabled()
  for (const route of pendingSkills.splice(0)) await route.fulfill({ json: { skills: [] } })
  await expect(page.getByTestId('batch-arm-submit')).toBeEnabled()
  await pick(page, 'batch-arm-provider', 'Kimi Code')
  await expect.poll(() => pendingSkills.length).toBeGreaterThan(0)
  await expect(page.getByTestId('batch-arm-submit')).toBeDisabled()
  const old = pendingSkills.splice(0)
  await pick(page, 'batch-arm-provider', 'Claude Code')
  await expect.poll(() => pendingSkills.length).toBeGreaterThan(0)
  for (const route of pendingSkills.splice(0)) await route.fulfill({ json: { skills: [] } })
  await expect(page.getByTestId('batch-arm-submit')).toBeEnabled()
  for (const route of old) await route.fulfill({ json: { skills: [{ name: 'obsolete' }] } })
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0].body.provider).toBe('claude')
  expect(posted[0].body).not.toHaveProperty('skill')
  expect(errors).toEqual([])
})

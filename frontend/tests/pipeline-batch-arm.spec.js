import { test, expect } from './auth-fixture.js'
import { openSection, workbenchPath } from './feature-page.js'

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
  await expect(page.getByTestId('batch-arm-service_tier')).toHaveCount(0)
  await expect(page.getByTestId('batch-arm-reasoning_summary')).toHaveCount(0)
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

test('test_batch_turn_options_compare_capable_rows', async ({ page }) => {
  const turn_options = { service_tier: ['default', 'priority'], reasoning_summary: ['none', 'concise'] }
  const codex = {
    ...provider('codex', 'Codex', 'opus'),
    fields: { sdk: [...fields, ...Object.keys(turn_options)] }, turn_options,
  }
  const tasks = [
    task(71, { provider: 'codex', service_tier: 'default', reasoning_summary: 'none' }),
    task(72, { provider: 'codex', service_tier: 'priority', reasoning_summary: 'concise' }),
    task(73),
  ]
  const { posted, errors } = await setup(page, tasks, {
    launchOptions: route => route.fulfill({ json: { ...options, providers: [...options.providers, codex] } }),
  })
  await openBatch(page, [71, 72, 73])
  for (const [field, label] of [['service_tier', 'Fast'], ['reasoning_summary', 'Concise']]) {
    const control = page.getByTestId(`batch-arm-${field}`)
    await expect(control).toContainText('Mixed')
    await pick(page, `batch-arm-${field}`, label)
    await expect(control).toHaveText(label)
  }
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(3)
  for (const { id, body } of posted) {
    if (id === 73) {
      expect(body).not.toHaveProperty('service_tier')
      expect(body).not.toHaveProperty('reasoning_summary')
    } else {
      expect(body).toMatchObject({ service_tier: 'priority', reasoning_summary: 'concise' })
    }
  }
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

const mixedProjects = [
  { id: 1, name: 'Repo Alpha', path: '/repo/a' },
  { id: 2, name: 'Repo Beta', path: '/repo/b' },
]
const proposedSlices = (projects = mixedProjects) => projects.map((project, index) => ({
  id: 71 + index, title: `Slice ${index + 1}`, project_id: project.id, cwd: project.path,
  branch: `feature/s${index + 1}`, base: `base-${index + 1}`, skill: `verify-${index + 1}`,
}))
const batchRow = (page, id) => page.getByTestId(`batch-arm-row-${id}`)
const directory = (page, id) => batchRow(page, id).getByRole('textbox', { name: `Directory for #${id}` })
const repository = (page, id) => batchRow(page, id).getByRole('combobox', { name: `Repository for #${id}` })
const skill = (page, id) => batchRow(page, id).getByRole('textbox', { name: 'Ordered skills (comma separated)' })
const base = (page, id) => batchRow(page, id).getByTestId('live-launch-worktree-base')

test('Codex batch Arm only releases a saved skill id for a different target', async ({ page }) => {
  const name = 'goal-verified-treenav'
  const saved = { provider: 'codex', skill: { name, id: 'saved-id', cwd: '/repo/a' } }
  const { posted, errors } = await setup(page, [task(71, saved), task(72, saved)], {
    launchOptions: route => route.fulfill({ json: {
      ...options, providers: [provider('codex', 'OpenAI Codex', 'opus')],
    } }),
    skills: route => {
      const cwd = new URL(route.request().url()).searchParams.get('cwd')
      const skills = cwd === '/repo/empty' ? [] : [{ name, id: cwd + '-id' }]
      return route.fulfill({ json: { cwd, skills } })
    },
  })
  await openBatch(page, [71, 72])
  await directory(page, 72).fill('/repo/empty')
  await expect(batchRow(page, 72).getByRole('alert')).toContainText(name)
  await expect(page.getByTestId('batch-arm-submit')).toBeDisabled()
  await directory(page, 72).fill('/repo/b')
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => posted.length).toBe(2)
  expect(posted.find(row => row.id === 71).body.skill.id).toBe('saved-id')
  expect(posted.find(row => row.id === 72).body.skill.id).toBe('/repo/b-id')
  expect(errors).toEqual([])
})

async function setupSlices(page, { projects = mixedProjects, reject } = {}) {
  const slices = proposedSlices(projects)
  const statuses = new Map(slices.map(({ id }) => [id, 'idea']))
  const requests = []
  const tasks = slices.map(({ id, title }) =>
    task(id, {}, { title, armed: null, project_id: mixedProjects[0].id }))
  const result = await setup(page, tasks, {
    projects,
    skills: route => route.fulfill({ json: { skills: ['verify-1', 'verify-2', 'custom-check'].map(name => ({ name })) } }),
  })
  await page.route('**/api/features/242/slices', route => route.fulfill({ json: {
    sliceable: true, rows: slices.map(({ id, title }, index) => ({
      n: `S${index + 1}`, title, task_id: id, task_status: statuses.get(id), depends_on: [],
    })),
  } }))
  for (const slice of slices) {
    await page.route(`**/api/tasks/${slice.id}/arm-proposal`, route => route.fulfill({ json: slice }))
  }
  await page.route('**/api/features/242/arm-slices', route => {
    const { items } = route.request().postDataJSON()
    requests.push(items)
    const armed = []
    const refused = []
    for (const item of items) {
      const reason = reject?.(item)
      if (reason) refused.push({ task_id: item.task_id, reason, field: 'base' })
      else {
        armed.push(item.task_id)
        statuses.set(item.task_id, 'armed')
      }
    }
    return route.fulfill({ json: { armed, refused } })
  })
  return { ...result, requests }
}

async function openSliceBatch(page) {
  await openSection(page, 'slices')
  await page.getByTestId('slices-arm-all').click()
  await expect(page.getByTestId('batch-arm-form')).toBeVisible()
}

test('test_feature_batch_arm_uses_active_theme', async ({ page, pipelineTheme }) => {
  await setupSlices(page)
  const dialog = page.getByTestId('batch-arm')
  for (const open of [() => openBatch(page, [71, 72]), () => openSliceBatch(page)]) {
    await open()
    const row = batchRow(page, 71)
    const controls = [
      page.getByTestId('batch-arm-provider'),
      repository(page, 71),
      directory(page, 71),
      row.getByTestId('live-launch-worktree-branch'),
    ]
    const label = dialog.getByTestId('batch-arm-shared').getByText('Provider', { exact: true })
    const worktree = row.getByRole('checkbox')
    if (pipelineTheme === 'pixel') {
      for (const control of [...controls, row]) await expect(control).toHaveCSS('border-radius', '0px')
      await expect(label).toHaveCSS('font-family', /Silkscreen/)
      await expect(worktree).toHaveCSS('appearance', 'none')
    } else {
      for (const control of [...controls, row]) await expect(control).not.toHaveCSS('border-radius', '0px')
      await expect(label).not.toHaveCSS('font-family', /Silkscreen/)
      await expect(worktree).toHaveCSS('appearance', 'auto')
    }
    await page.keyboard.press('Escape')
    await expect(dialog).toHaveCount(0)
  }
})

test('test_feature_batch_arm_uses_slice_repository_prefills', async ({ page }) => {
  const projects = [...mixedProjects]
  const { posted, requests } = await setupSlices(page, { projects })
  const added = { id: 3, name: 'Repo Gamma', path: '/repo/c' }
  await page.route('**/api/repos/probe?*', route => route.fulfill({ json: {
    path: added.path, exists: true, is_git: true, child_repos: [], workspace_id: null,
  } }))
  await page.route('**/api/repos', route => {
    if (route.request().method() !== 'POST') return route.fallback()
    projects.push(added)
    return route.fulfill({ json: { ok: true, repo: added } })
  })
  async function expectPrefills() {
    await expect(page.getByTestId('batch-arm-shared').getByTestId('batch-arm-one_shot')).toBeVisible()
    for (const slice of proposedSlices()) {
      await expect(repository(page, slice.id)).toHaveText(mixedProjects.find(p => p.id === slice.project_id).name)
      await expect(directory(page, slice.id)).toHaveValue(slice.cwd)
      await expect(base(page, slice.id)).toHaveValue(slice.base)
      await expect(batchRow(page, slice.id).getByTestId('live-launch-worktree-branch')).toHaveValue(slice.branch)
      await expect(skill(page, slice.id)).toHaveValue(slice.skill)
    }
  }
  await openBatch(page, [71, 72])
  await expectPrefills()
  await page.keyboard.press('Escape')
  await expect(page.getByTestId('batch-arm')).toHaveCount(0)
  await openSliceBatch(page)
  await expectPrefills()
  await repository(page, 71).click()
  await page.getByRole('option', { name: 'Repo Beta' }).click()
  await expect(directory(page, 71)).toHaveValue('/repo/b')
  await repository(page, 71).click()
  await page.getByRole('option', { name: '+ Add project…', exact: true }).click()
  await page.getByTestId('add-project-path').fill(added.path)
  await page.getByTestId('add-project-submit').click()
  await page.getByTestId('add-project-submit').click()
  await expect(page.getByTestId('add-project-dialog')).toHaveCount(0)
  await expect(repository(page, 71)).toHaveText(added.name)
  await expect(directory(page, 72)).toHaveValue('/repo/b')
  await directory(page, 71).fill('/repo/c/subdir')
  await skill(page, 71).fill('custom-check')
  await page.getByTestId('batch-arm-submit').click()
  await expect(page.getByTestId('batch-arm')).toHaveCount(0)
  expect(posted).toEqual([])
  expect(requests).toHaveLength(1)
  expect(requests[0]).toMatchObject([
    { task_id: 71, cwd: '/repo/c/subdir', worktree: { base: 'base-1', branch: 'feature/s1' }, skill: { name: 'custom-check' } },
    { task_id: 72, cwd: '/repo/b', worktree: { base: 'base-2', branch: 'feature/s2' }, skill: { name: 'verify-2' } },
  ])
})

test('test_feature_batch_arm_retries_only_failed_rows', async ({ page }) => {
  const { requests } = await setupSlices(page, {
    reject: item => item.task_id === 72 && item.worktree.base !== 'fixed-base' ? 'Base is missing in Repo Beta' : '',
  })
  await openSliceBatch(page)
  await skill(page, 72).fill('custom-check')
  await page.getByTestId('batch-arm-submit').click()
  await expect(page.getByTestId('slice-task-S1')).toContainText('armed')
  await expect(page.getByTestId('slice-task-S2')).toContainText('idea')
  await expect(batchRow(page, 71)).toHaveCount(0)
  await expect(batchRow(page, 72).getByRole('alert')).toContainText('Base is missing in Repo Beta')
  await expect(batchRow(page, 72).getByRole('alert').locator('code')).toHaveText('base')
  await expect(directory(page, 72)).toHaveValue('/repo/b')
  await expect(base(page, 72)).toHaveValue('base-2')
  await expect(skill(page, 72)).toHaveValue('custom-check')
  await base(page, 72).fill('fixed-base')
  await page.getByTestId('batch-arm-submit').click()
  await expect(page.getByTestId('batch-arm')).toHaveCount(0)
  await expect(page.getByTestId('slice-task-S2')).toContainText('armed')
  expect(requests.map(items => items.map(item => item.task_id))).toEqual([[71, 72], [72]])
  expect(requests[1][0]).toEqual({
    ...requests[0][1], worktree: { ...requests[0][1].worktree, base: 'fixed-base' },
  })
})

test('test_feature_batch_arm_keyboard_and_narrow_viewport', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 520 })
  const projects = mixedProjects.map(project => ({
    ...project, path: `/Users/example/${'long-repository-directory/'.repeat(8)}${project.id}`,
  }))
  const { requests } = await setupSlices(page, { projects })
  await openSliceBatch(page)
  const dialog = page.getByTestId('batch-arm')

  const targets = [
    page.getByTestId('batch-arm-provider'), repository(page, 71), directory(page, 71),
    repository(page, 72), directory(page, 72), page.getByTestId('batch-arm-submit'),
  ]
  for (const target of targets) {
    for (let tabs = 0; tabs < 25 && !await target.evaluate(el => el === document.activeElement); tabs++) {
      await page.keyboard.press('Tab')
    }
    await expect(target).toBeFocused()
    await expect(target).toBeInViewport({ ratio: 0.95 })
    const box = await target.boundingBox()
    expect(box.x).toBeGreaterThanOrEqual(0)
    expect(box.x + box.width).toBeLessThanOrEqual(320)
  }
  const scroll = await dialog.evaluate(el => ({
    top: el.scrollTop, vertical: el.scrollHeight - el.clientHeight, horizontal: el.scrollWidth - el.clientWidth,
  }))
  expect(scroll.top).toBeGreaterThan(0)
  expect(scroll.vertical).toBeGreaterThan(0)
  expect(scroll.horizontal).toBe(0)
  await page.keyboard.press('Enter')
  await expect(dialog).toHaveCount(0)
  expect(requests[0].map(item => item.cwd)).toEqual(projects.map(project => project.path))
})

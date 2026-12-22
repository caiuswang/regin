/**
 * Feature #140 S4 — the arm sheets pick a provider from launch-options'
 * `providers`, and show and send only what that provider declares
 * (Invariant 4). The stubs answer as `registry.launch_provider_rows` does.
 */
import { test, expect } from './auth-fixture.js'
import { pickChoice } from './helpers/choice.js'

const ALL = ['model', 'permission_mode', 'effort']
const model = (id, efforts = [], label = id) => ({ id, label, efforts, default_effort: '' })
const CLAUDE = {
  id: 'claude', display_name: 'Claude Code', binary: 'claude', available: true,
  launch_modes: ['sdk', 'tmux'], fields: { sdk: ALL, tmux: ALL },
  labels: { sdk: 'Agent SDK', tmux: 'tmux' },
  models: [model('opus', ['high', 'xhigh']), model('sonnet', ['high', 'xhigh'])], default_model: '',
  permission_modes: ['default', 'acceptEdits'], default_permission_mode: 'default',
}
// A provider that declares only a model, which is what kimi was before F206.
const KIMI = {
  id: 'kimi', display_name: 'Kimi Code', binary: 'kimi', available: true,
  launch_modes: ['sdk'], fields: { sdk: ['model'] }, labels: { sdk: 'ACP' },
  models: [], default_model: '', permission_modes: [], default_permission_mode: '',
}
// F206: kimi as its config.toml and ACP modes describe it.
const KIMI_F206 = {
  ...KIMI,
  launch_modes: ['sdk', 'tmux'], labels: { sdk: 'ACP', tmux: 'tmux' },
  fields: { sdk: ALL, tmux: ['model'] },
  models: [model('kimi-code/k3', ['low', 'high', 'max'], 'K3'),
           model('kimi-code/kimi-for-coding-highspeed', [], 'K2.7 Code Highspeed')],
  default_model: 'kimi-code/kimi-for-coding-highspeed',
  permission_modes: ['yolo', 'auto', 'plan', 'default'], default_permission_mode: 'yolo',
}
const CODEX = {
  id: 'codex2', display_name: 'Other CLI', binary: 'othercli', available: false,
  launch_modes: ['sdk'], fields: { sdk: [] }, labels: { sdk: 'Channel' },
  models: [], default_model: '', permission_modes: [], default_permission_mode: '',
}

const TASK = {
  id: 64, title: 'provider slice', status: 'idea', priority: 'none', body: '',
  kind: 'task', created_at: '2026-09-01T00:00:00Z',
  updated_at: '2026-09-01T00:00:00Z', tags: [], project_id: null,
  feature_id: null, run_count: 0, attachments: [], comments: [], deps: [],
  action: 'arm', waits_on: null,
  menu: ['arm', 'edit', 'deps', 'mark_done', 'archive', 'delete'],
}

async function pick(page, testid, label) {
  await page.getByTestId(testid).click()
  await page.getByRole('option', { name: label, exact: true }).click()
}

async function openArmSheet(page, { providers = [CLAUDE, KIMI], runs = [] } = {}) {
  const posted = []
  const skillQueries = []
  await page.route('**/api/tasks/64/runs', route => route.fulfill({ json: { runs } }))
  await page.route('**/api/tasks/64/arm-proposal', route =>
    route.fulfill({ status: 404, json: { error: 'not a slice' } }))
  await page.route(/\/api\/tasks\/64(\?|$)/, route =>
    route.fulfill({ json: { task: TASK, feature: null, armed: null } }))
  await page.route('**/api/tasks/64/arm', (route) => {
    posted.push(route.request().postDataJSON())
    return route.fulfill({ json: { task: TASK, armed: null } })
  })
  await page.route('**/api/agent-runs/skill-options*', (route) => {
    const url = new URL(route.request().url())
    skillQueries.push(url.searchParams.get('provider'))
    return route.fulfill({ json: { skills: [] } })
  })
  await page.route('**/api/agent-runs/launch-options', route => route.fulfill({ json: {
    enabled: true, cwds: [], models: ['opus', 'sonnet'],
    permission_modes: ['default', 'acceptEdits'], efforts: ['high'],
    default_permission_mode: 'default', detached_detail: '', providers,
  } }))
  await page.goto('/tasks/64')
  await page.getByTestId('task-detail-actions').getByTestId('task-menu').click()
  await page.getByTestId('task-verb-arm').click()
  await expect(page.getByTestId('task-arm-form')).toBeVisible()
  return { posted, skillQueries }
}

test('test_arm_sheet_provider_picker_lists_available_providers', async ({ page }) => {
  await openArmSheet(page, { providers: [CLAUDE, KIMI, CODEX] })

  const picker = page.getByTestId('task-arm-provider')
  await expect(picker).toContainText('Claude Code')
  await picker.click()
  await expect(page.getByRole('option', { name: 'Kimi Code', exact: true })).toBeEnabled()
  const missing = page.getByRole('option', { name: 'Other CLI — othercli not on PATH' })
  await expect(missing).toHaveAttribute('data-disabled', /.*/)
})

test('test_kimi_arm_hides_claude_only_fields', async ({ page }) => {
  const { skillQueries } = await openArmSheet(page)
  await expect(page.getByTestId('task-arm-mode')).toBeVisible()
  await expect(page.getByTestId('task-arm-effort')).toBeVisible()

  await pick(page, 'task-arm-provider', 'Kimi Code')
  await expect(page.getByTestId('task-arm-mode')).toHaveCount(0)
  await expect(page.getByTestId('task-arm-effort')).toHaveCount(0)
  await expect(page.getByTestId('task-arm-model')).toBeVisible()
  // Kimi has no Claude aliases to offer.
  await page.getByTestId('task-arm-model').click()
  await expect(page.getByRole('option', { name: 'opus', exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')
  // Launch offers only the declared channel, under the provider's own label.
  await expect(page.getByTestId('task-arm-launch')).toContainText('ACP')
  await expect(page.getByTestId('task-arm-launch')).not.toContainText('tmux')
  // The skill menu is the picked provider's.
  await expect.poll(() => skillQueries.at(-1)).toBe('kimi')
})

test('test_kimi_arm_body_carries_provider_and_no_claude_fields', async ({ page }) => {
  const { posted } = await openArmSheet(page)
  await pick(page, 'task-arm-mode', 'acceptEdits')
  await pick(page, 'task-arm-provider', 'Kimi Code')
  await page.getByTestId('task-arm-submit').click()

  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0].provider).toBe('kimi')
  expect(posted[0]).not.toHaveProperty('permission_mode')
  expect(posted[0]).not.toHaveProperty('effort')
  expect(posted[0].launch).toBe('sdk')
  expect(posted[0].model).toBe('')
})

test('test_arm_prefs_drop_model_on_provider_switch', async ({ page }) => {
  await page.addInitScript(() => {
    if (!sessionStorage.getItem('seeded')) {
      sessionStorage.setItem('seeded', '1')
      localStorage.setItem('regin.tasks.arm.last', JSON.stringify({ model: 'opus' }))
    }
  })
  const { posted } = await openArmSheet(page)
  await expect(page.getByTestId('task-arm-model')).toContainText('opus')

  await pick(page, 'task-arm-provider', 'Kimi Code')
  await expect(page.getByTestId('task-arm-model')).not.toContainText('opus')
  await page.getByTestId('task-arm-submit').click()
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0].model).toBe('')
  await expect(page.getByTestId('task-arm')).toHaveCount(0)

  // The switch is what is remembered, so the next sheet opens on kimi.
  const stored = await page.evaluate(
    () => JSON.parse(localStorage.getItem('regin.tasks.arm.last')))
  expect(stored.provider).toBe('kimi')
})

test('test_arm_prefs_keep_provider_of_a_run_that_named_none', async ({ page }) => {
  // A run armed before providers existed ran on claude with a claude model;
  // a later kimi arm must not re-aim it at kimi with that model.
  await page.addInitScript(() => localStorage.setItem(
    'regin.tasks.arm.last', JSON.stringify({ provider: 'kimi' })))
  const runs = [{ id: 9, attempt: 1, status: 'failed', trace_id: 'x', live: false,
                  params: { model: 'opus' } }]
  const { posted } = await openArmSheet(page, { runs })
  await expect(page.getByTestId('task-arm-provider')).toContainText('Claude Code')
  await expect(page.getByTestId('task-arm-model')).toContainText('opus')
  await page.getByTestId('task-arm-submit').click()
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).toMatchObject({ provider: 'claude', model: 'opus' })
})

test('test_claude_arm_sheet_unchanged', async ({ page }) => {
  const { posted, skillQueries } = await openArmSheet(page)
  for (const id of ['task-arm-mode', 'task-arm-model', 'task-arm-effort']) {
    await expect(page.getByTestId(id)).toBeVisible()
  }
  await expect(page.getByTestId('task-arm-launch')).toContainText('SDK')
  await pickChoice(page, 'task-arm-launch', 'tmux')
  await pick(page, 'task-arm-model', 'sonnet')
  await page.getByTestId('task-arm-submit').click()

  await expect.poll(() => posted.length).toBe(1)
  expect(Object.keys(posted[0]).sort()).toEqual([
    'autorun', 'cwd', 'effort', 'launch', 'model', 'one_shot',
    'permission_mode', 'provider',
  ])
  expect(posted[0]).toMatchObject({ provider: 'claude', model: 'sonnet', launch: 'tmux' })
  expect(skillQueries[0]).toBe('claude')
})

test('test_slice_arm_sheet_offers_provider', async ({ page }) => {
  const FID = 243
  const bodies = []
  await page.route(new RegExp(`/api/features/${FID}$`), route => route.fulfill({ json: {
    id: FID, title: 'Kimi slices', origin: 'native', project_id: null,
    external_ref: null, external_url: null, sync_error: null,
    body: '## Work slices', synced_at: null, stage_live: true,
    stage: { stage: 'spec', blurb: 'in spec', rounds: 0, claimed_at: null,
             open_defects: 0, escapes: 0 },
    cost: { usd: null, sessions: 0, recalled: 0, shared: 0, gaps: {} },
    work_time: { active_work_ms: 0, gaps: {} }, tokens: { input: 0, output: 0 },
    sessions: { rows: [], gaps: { traceless_runs: 0 } },
    defects: { open: 0, total: 0, escapes: 0 },
    coverage: { declared_sessions: 0, all_sessions: 0, declared_usd: 0, all_usd: 0 },
    verbs: [], ship_check: { allowed: true, open_tasks: [], open_defects: [], warnings: [] },
    next_step: null, slice_tasks: 1,
  } }))
  await page.route(new RegExp(`/api/features/${FID}/slices$`), route => route.fulfill({ json: {
    sliceable: true, refusal: null,
    rows: [{ n: 'S1', title: 'only', depends_on: [], base: 'main', skill: null,
             task_id: 81, task_status: 'idea' }],
  } }))
  await page.route(/\/api\/tasks\/81\/arm-proposal$/, route => route.fulfill({ json: {
    branch: 'f243/s1', base: 'main', skill: '' } }))
  await page.route(new RegExp(`/api/features/${FID}/arm-slices$`), (route) => {
    bodies.push(route.request().postDataJSON())
    return route.fulfill({ json: { armed: [81], refused: [] } })
  })
  await page.route('**/api/agent-runs/launch-options', route => route.fulfill({ json: {
    enabled: true, models: [], permission_modes: [], efforts: [], cwds: [],
    default_permission_mode: 'default', providers: [CLAUDE, KIMI],
  } }))
  await page.goto(`/features/${FID}#slices`)
  await page.getByTestId('feature-slices').getByTestId('slices-arm-all').click()
  await expect(page.getByTestId('batch-arm-form')).toBeVisible()

  await expect(page.getByTestId('batch-arm-provider')).toContainText('Claude Code')
  await pick(page, 'batch-arm-provider', 'Kimi Code')
  await page.getByTestId('batch-arm-submit').click()
  await expect.poll(() => bodies.length).toBe(1)
  expect(bodies[0].items[0]).toMatchObject({ task_id: 81, provider: 'kimi' })
})

test('test_arm_sheet_clears_effort_on_provider_switch', async ({ page }) => {
  const { posted } = await openArmSheet(page, { providers: [CLAUDE, KIMI_F206] })
  await pick(page, 'task-arm-effort', 'xhigh')
  await expect(page.getByTestId('task-arm-effort')).toContainText('xhigh')

  await pick(page, 'task-arm-provider', 'Kimi Code')
  // Unset model is kimi's default, highspeed, which has no effort knob.
  await expect(page.getByTestId('task-arm-effort')).toHaveCount(0)
  await pick(page, 'task-arm-model', 'K2.7 Code Highspeed')
  await expect(page.getByTestId('task-arm-effort')).toHaveCount(0)
  // Kimi's own modes, not Claude's.
  await page.getByTestId('task-arm-mode').click()
  await expect(page.getByRole('option', { name: 'yolo', exact: true })).toBeVisible()
  await expect(page.getByRole('option', { name: 'acceptEdits', exact: true })).toHaveCount(0)
  await page.keyboard.press('Escape')
  await page.getByTestId('task-arm-submit').click()

  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).toMatchObject({ provider: 'kimi', model: 'kimi-code/kimi-for-coding-highspeed' })
  expect(posted[0]).not.toHaveProperty('effort')
})

test('test_arm_sheet_offers_the_picked_models_efforts', async ({ page }) => {
  const { posted } = await openArmSheet(page, { providers: [CLAUDE, KIMI_F206] })
  await pick(page, 'task-arm-provider', 'Kimi Code')
  await pick(page, 'task-arm-model', 'K3')
  await page.getByTestId('task-arm-effort').click()
  await expect(page.getByRole('option', { name: 'max', exact: true })).toBeVisible()
  await expect(page.getByRole('option', { name: 'xhigh', exact: true })).toHaveCount(0)
  await page.getByRole('option', { name: 'max', exact: true }).click()
  // Switching to a model without the knob clears the pick rather than send it.
  await pick(page, 'task-arm-model', 'K2.7 Code Highspeed')
  await expect(page.getByTestId('task-arm-effort')).toHaveCount(0)
  await pick(page, 'task-arm-model', 'K3')
  await expect(page.getByTestId('task-arm-effort')).not.toContainText('max')
  // A pane launch carries only the model for kimi.
  await pickChoice(page, 'task-arm-launch', 'tmux')
  await expect(page.getByTestId('task-arm-mode')).toHaveCount(0)
  await expect(page.getByTestId('task-arm-effort')).toHaveCount(0)
  await page.getByTestId('task-arm-submit').click()
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).toMatchObject({ provider: 'kimi', model: 'kimi-code/k3', launch: 'tmux' })
  expect(posted[0]).not.toHaveProperty('effort')
  expect(posted[0]).not.toHaveProperty('permission_mode')
})

test('test_arm_submit_waits_for_current_options_and_skill_validation', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('regin.tasks.arm.last', JSON.stringify({
    provider: 'claude', model: 'opus', effort: 'high', launch: 'tmux', skills: ['review'],
  })))
  const posted = []
  const errors = []
  await page.route('**/api/tasks/64/comments', route => route.fulfill({ json: { comments: [] } }))
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/api/tasks/64/runs', route => route.fulfill({ json: { runs: [] } }))
  await page.route('**/api/tasks/64/arm-proposal', route => route.fulfill({ status: 404, json: {} }))
  await page.route(/\/api\/tasks\/64(\?|$)/, route => route.fulfill({ json: { task: TASK, armed: null } }))
  await page.route('**/api/tasks/64/arm', route => {
    posted.push(route.request().postDataJSON())
    return route.fulfill({ json: { task: TASK } })
  })
  let optionsRoute
  let releaseOptions
  const optionsWaiting = new Promise(resolve => { releaseOptions = resolve })
  await page.route('**/api/agent-runs/launch-options', async route => {
    optionsRoute = route
    await optionsWaiting
    await route.fulfill({ json: { enabled: true, providers: [CLAUDE, KIMI_F206], cwds: [] } })
  })
  const pendingSkills = []
  await page.route('**/api/agent-runs/skill-options*', route => {
    pendingSkills.push(route)
  })
  await page.goto('/tasks/64')
  await page.getByTestId('task-detail-actions').getByTestId('task-menu').click()
  await page.getByTestId('task-verb-arm').click()
  await expect.poll(() => !!optionsRoute).toBe(true)
  await expect(page.getByTestId('task-arm-submit')).toBeDisabled()
  releaseOptions()
  await expect.poll(() => pendingSkills.length).toBe(1)
  await expect(page.getByTestId('task-arm-submit')).toBeDisabled()
  await pendingSkills[0].fulfill({ json: { skills: [{ name: 'review' }] } })
  await expect(page.getByTestId('task-arm-submit')).toBeEnabled()
  await pick(page, 'task-arm-provider', 'Kimi Code')
  await expect.poll(() => pendingSkills.length).toBe(2)
  await expect(page.getByTestId('task-arm-submit')).toBeDisabled()
  await pick(page, 'task-arm-provider', 'Claude Code')
  await expect.poll(() => pendingSkills.length).toBe(3)
  await pendingSkills[2].fulfill({ json: { skills: [] } })
  await expect(page.getByText('Unsupported choices were cleared', { exact: false })).toBeVisible()
  await expect(page.getByTestId('task-arm-submit')).toBeEnabled()
  await pendingSkills[1].fulfill({ json: { skills: [{ name: 'review' }] } })
  await page.getByTestId('task-arm-submit').click()
  await expect.poll(() => posted.length).toBe(1)
  expect(posted[0]).not.toHaveProperty('skill')
  expect(posted[0].provider).toBe('claude')
  expect(errors).toEqual([])
})

test('Codex task arm saves the selected speed and reasoning summary', async ({ page }) => {
  const codex = {
    ...CLAUDE,
    id: 'codex', display_name: 'OpenAI Codex', binary: 'codex',
    launch_modes: ['sdk'],
    fields: { sdk: [...ALL, 'service_tier', 'reasoning_summary'] },
    turn_options: { service_tier: ['default', 'priority'], reasoning_summary: ['concise', 'none'] },
  }
  const { posted } = await openArmSheet(page, { providers: [CLAUDE, codex] })

  await expect(page.getByTestId('task-arm-service_tier')).toHaveCount(0)
  await pick(page, 'task-arm-provider', 'OpenAI Codex')
  await pick(page, 'task-arm-service_tier', 'Fast')
  await pick(page, 'task-arm-reasoning_summary', 'Concise')
  await page.getByTestId('task-arm-submit').click()
  await expect.poll(() => posted[0]).toMatchObject({
    provider: 'codex', service_tier: 'priority', reasoning_summary: 'concise',
  })

  await expect(page.getByTestId('task-arm-form')).toHaveCount(0)
  await page.reload()
  await page.getByTestId('task-detail-actions').getByTestId('task-menu').click()
  await page.getByTestId('task-verb-arm').click()
  await expect(page.getByTestId('task-arm-service_tier')).toContainText('Fast')
  await expect(page.getByTestId('task-arm-reasoning_summary')).toContainText('Concise')
})

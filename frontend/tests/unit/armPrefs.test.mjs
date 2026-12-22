import { test, after } from 'node:test'
import assert from 'node:assert/strict'
import { createServer } from 'vite'

const values = new Map()
globalThis.localStorage = {
  getItem: key => values.get(key) ?? null,
  setItem: (key, value) => values.set(key, value),
  removeItem: key => values.delete(key),
}
const server = await createServer({ configFile: false, server: { middlewareMode: true, watch: null } })
after(() => server.close())
const { prefilledArmDraft, rememberArm, rememberBatchArm, ARM_PREFS_KEY } = await server.ssrLoadModule('/src/composables/useArmPrefs.js')
const draft = overrides => ({
  provider: 'claude', cwd: '/other', model: 'opus', effort: 'low', permission_mode: '',
  launch: 'tmux', skills: ['review'], skillArgs: 'changes', one_shot: false, ...overrides,
})

test('test_arm_preferences_preserve_effort_and_launch_with_safe_precedence', () => {
  values.clear()
  rememberArm(draft())
  const seeded = prefilledArmDraft({ project_id: 9 }, { proposal: { branch: 'own', base: 'master' } }).draft
  assert.equal(seeded.effort, 'low')
  assert.equal(seeded.launch, 'tmux')
  assert.equal(seeded.permission_mode, '')
  assert.equal(seeded.one_shot, false)
  assert.equal(seeded.worktreeBranch, 'own')
  assert.equal(seeded.cwd, '')
  const history = prefilledArmDraft({}, { lastRun: { params: { effort: '', launch: 'sdk', cwd: '/own' } } }).draft
  assert.equal(history.effort, '')
  assert.equal(history.launch, '')
  assert.equal(history.cwd, '/own')
  const pending = prefilledArmDraft({ armed: { params: { effort: 'medium', launch: 'sdk', one_shot: true } } }).draft
  assert.equal(pending.effort, 'medium')
  assert.equal(pending.launch, '')
  assert.equal(pending.one_shot, true)
  const other = prefilledArmDraft({}, { lastRun: { params: { provider: 'kimi' } } }).draft
  assert.equal(other.model, '')
  assert.equal(other.effort, '')
  assert.deepEqual(other.skills, [])
})

test('mixed accepted batch remembers common choices only', () => {
  values.clear()
  rememberBatchArm([draft(), draft({ model: 'sonnet', effort: 'medium' })])
  const kept = JSON.parse(values.get(ARM_PREFS_KEY))
  assert.equal(kept.launch, 'tmux')
  assert.equal(kept.auto_close, false)
  assert.equal(Object.hasOwn(kept, 'model'), false)
  assert.equal(Object.hasOwn(kept, 'effort'), false)
  assert.equal(Object.hasOwn(kept, 'cwd'), false)
  const before = values.get(ARM_PREFS_KEY)
  rememberBatchArm([])
  assert.equal(values.get(ARM_PREFS_KEY), before)
})

test('accepted explicit defaults replace previously remembered choices', () => {
  rememberArm(draft({ model: '', effort: '', launch: '', skills: [], skillArgs: '', permission_mode: '' }))
  const next = prefilledArmDraft({}).draft
  assert.equal(next.effort, '')
  assert.equal(next.launch, '')
  assert.deepEqual(next.skills, [])
  rememberArm(draft({ model: '__custom__', modelCustom: 'my-id' }))
  assert.equal(prefilledArmDraft({}).draft.model, 'my-id')
})


test('mixed fields preserve previous choices and provider changes invalidate old fields', () => {
  rememberArm(draft({ model: 'prior', effort: 'high' }))
  rememberBatchArm([draft()], [draft(), draft({ model: 'sonnet', effort: 'medium' })])
  const kept = JSON.parse(values.get(ARM_PREFS_KEY))
  assert.equal(kept.model, 'prior')
  assert.equal(kept.effort, 'high')
  rememberBatchArm([draft({ provider: 'kimi', model: '' })], [draft({ provider: 'kimi', model: '' })])
  assert.equal(JSON.parse(values.get(ARM_PREFS_KEY)).model, '')
})

test('explicit proposal and history auto-close values beat recall', () => {
  values.clear()
  assert.equal(prefilledArmDraft({}, { proposal: { one_shot: false } }).draft.one_shot, false)
  assert.equal(prefilledArmDraft({}, { lastRun: { params: { one_shot: false } } }).draft.one_shot, false)
  rememberArm(draft({ one_shot: false }))
  assert.equal(prefilledArmDraft({}, { proposal: { one_shot: true }, lastRun: { params: { one_shot: false } } }).draft.one_shot, true)
})

test('Codex batch remembers shared turn options and respects task overrides', () => {
  values.clear()
  const codex = draft({ provider: 'codex', service_tier: 'priority', reasoning_summary: 'concise' })
  rememberBatchArm([codex, { ...codex, model: 'another' }])
  const next = prefilledArmDraft({}).draft
  assert.equal(next.service_tier, 'priority')
  assert.equal(next.reasoning_summary, 'concise')

  const proposed = prefilledArmDraft({}, {
    proposal: { provider: 'codex', service_tier: '' },
    lastRun: { params: { provider: 'codex', reasoning_summary: 'none' } },
  }).draft
  assert.equal(proposed.service_tier, '')
  assert.equal(proposed.reasoning_summary, 'none')

  const defaults = draft({ service_tier: '', reasoning_summary: '' })
  rememberBatchArm([defaults, { ...defaults, provider: 'codex' }])
  assert.equal(prefilledArmDraft({}).draft.service_tier, 'priority')
  assert.equal(prefilledArmDraft({}).draft.reasoning_summary, 'concise')

  rememberArm({ ...codex, service_tier: '', reasoning_summary: '' })
  assert.equal(prefilledArmDraft({}).draft.service_tier, '')
  assert.equal(prefilledArmDraft({}).draft.reasoning_summary, '')
})

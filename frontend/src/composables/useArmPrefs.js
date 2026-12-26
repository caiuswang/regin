import { CUSTOM_MODEL, DEFAULT_PROVIDER, armDraft } from './useTaskArm.js'
import api from '../api'
import { TURN_OPTION_FIELDS } from '../utils/launchVocabulary.js'

// Arming is a privileged write, so the remembered draft is deliberately narrow:
// only the fields that describe HOW an operator runs things, never task-specific
// targets or prompt text. A worktree branch is named for one task — reusing it
// would put two tasks on the same checkout — and `skillArgs` is per-task prompt
// text appended right after `/<skill>`, so carrying it from task A into task B
// injects task A's instructions into task B's prompt. `LaunchWorktreeFields`
// already seeds its own base from whichever repo is picked.
const KEY = 'regin.tasks.arm.last'
// `provider` leads: a remembered model is only recalled under the provider it
// was picked for.
const PROVIDER_FIELDS = [
  'model', 'permission_mode', 'effort', ...TURN_OPTION_FIELDS,
  'skills', 'launch',
]
const REMEMBERED = ['provider', 'cwd', ...PROVIDER_FIELDS]
// Stored under its own key, not `one_shot`: older stores wrote `one_shot:
// false` for every arm because that was the unticked default, and reading it
// back would silently opt everyone out of the new auto-close default.
const AUTO_CLOSE = 'auto_close'

function read() {
  try {
    const raw = localStorage.getItem(KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed) ? parsed : null
  } catch {
    return null
  }
}

/** Persist the draft that the server just accepted.
 *
 * Only a successful arm is worth remembering: a draft the server refused would
 * come back to prefill the next task with the exact payload that was rejected.
 *
 * The RESOLVED model is stored, never the `custom…` sentinel. The sentinel
 * names a slot in this form, not a model — storing it would let the next
 * sheet's `adoptUnlisted` read `__custom__` as an unlisted id, move it into
 * the custom input, and arm a task with `model: "__custom__"` (which
 * `lib/tasks/arm.py` accepts as a free string and only the launch would reject).
 */
function reusableChoices(draft) {
  const kept = Object.fromEntries(REMEMBERED.map(field => [field, draft[field]]))
  kept.model = draft.model === CUSTOM_MODEL ? draft.modelCustom.trim() : draft.model
  kept.provider = draft.provider || DEFAULT_PROVIDER
  kept.skills = [...draft.skills]
  kept[AUTO_CLOSE] = draft.one_shot !== false
  return kept
}

function store(kept) {
  try {
    localStorage.setItem(KEY, JSON.stringify(kept))
  } catch {
    // Storage failure must not turn an accepted arm into a refusal.
  }
}

export function rememberArm(draft) {
  store(reusableChoices(draft))
}

export function rememberBatchArm(drafts, allDrafts = drafts) {
  if (!drafts.length) return
  const choices = allDrafts.map(reusableChoices)
  const kept = Object.fromEntries(Object.entries(choices[0]).filter(([key, value]) =>
    choices.every(choice => JSON.stringify(choice[key]) === JSON.stringify(value))))
  // A model, effort or permission cannot be recalled without its provider axis.
  if (!Object.hasOwn(kept, 'provider')) {
    for (const field of PROVIDER_FIELDS) delete kept[field]
  }
  delete kept.cwd
  const previous = read() || {}
  delete previous.skillArgs
  if (Object.hasOwn(kept, 'provider') && (previous.provider || DEFAULT_PROVIDER) !== kept.provider) {
    for (const field of PROVIDER_FIELDS) delete previous[field]
  }
  store({ ...previous, ...kept })
}

export function forgetArm() {
  try {
    localStorage.removeItem(KEY)
  } catch {
    // Nothing was stored, so nothing is left to recall.
  }
}

/** Does this draft still hold anything a previous arm put there?
 *
 * Asked again after the options load, because `pruneUnlisted` can drop every
 * recalled value — an install that no longer offers the stored repo leaves a
 * blank form, and a banner over a blank form claims a carry-over that is not
 * there.
 */
export function hasRecalledValues(draft) {
  return draft.one_shot === false || REMEMBERED.some(field => field === 'provider'
    ? !isEmpty(draft.provider) && draft.provider !== DEFAULT_PROVIDER
    : !isEmpty(draft[field]))
}

/** The auto-close tick a fresh arm opens with: on, unless the operator's
 * last arm turned it off. */
export function rememberedAutoClose() {
  return read()?.[AUTO_CLOSE] !== false
}

/** A slice row's proposal as an attempt; omitted fields stay absent. */
export function proposalAttempt(proposal) {
  if (!proposal) return null
  const params = { ...(proposal.params || {}) }
  for (const field of ['provider', 'model', 'permission_mode', 'effort', ...TURN_OPTION_FIELDS, 'launch', 'one_shot']) {
    if (Object.hasOwn(proposal, field)) params[field] = proposal[field]
  }
  if (proposal.cwd != null) params.cwd = proposal.cwd
  else if (params.cwd == null) delete params.cwd
  if (Object.hasOwn(proposal, 'branch')) {
    params.worktree = proposal.branch ? { branch: proposal.branch, base: proposal.base || '' } : null
  }
  if (Object.hasOwn(proposal, 'skill')) {
    params.skill = typeof proposal.skill === 'string' ? { name: proposal.skill } : proposal.skill
  }
  return { params }
}

function isEmpty(value) {
  return value === '' || value === false || value == null
    || (Array.isArray(value) && !value.length)
}

function usableStored(field, value) {
  if (field === 'skills') return Array.isArray(value) && value.every(name => typeof name === 'string' && !!name)
  return typeof value === 'string' && value !== CUSTOM_MODEL
}

function sourceFields(attempt) {
  const params = attempt.params || {}
  const from = armDraft({ armed: attempt })
  const values = {}
  for (const field of ['provider', 'cwd', 'model', 'permission_mode', 'effort', ...TURN_OPTION_FIELDS, 'launch', 'one_shot']) {
    if (Object.hasOwn(params, field)) values[field] = from[field]
  }
  if (Object.hasOwn(params, 'worktree')) {
    for (const field of ['useWorktree', 'worktreeBranch', 'worktreeBase']) values[field] = from[field]
  }
  if (Object.hasOwn(params, 'skill')) {
    values.skills = from.skills
    values.skillChoice = from.skillChoice
    values.skillArgs = from.skillArgs
  }
  if (Object.hasOwn(attempt, 'autorun')) values.autorun = from.autorun
  return values
}

export function prefilledArmDraft(task, { proposal = null, lastRun = null, integration = '' } = {}) {
  const draft = armDraft(task)
  if (task?.armed?.params) return { draft: withProvider(draft), recalled: false, recalledFields: [] }
  const supplied = new Set()
  for (const attempt of [proposalAttempt(proposal), lastRun].filter(Boolean)) {
    const values = sourceFields(attempt)
    if (attempt === lastRun && !Object.hasOwn(values, 'provider')) values.provider = DEFAULT_PROVIDER
    for (const [field, value] of Object.entries(values)) {
      if (supplied.has(field)) continue
      if (attempt === lastRun && supplied.has('provider')
        && values.provider !== draft.provider && !['cwd', 'useWorktree', 'worktreeBranch', 'worktreeBase', 'autorun', 'one_shot'].includes(field)) continue
      draft[field] = value
      supplied.add(field)
    }
  }
  if (!proposal && !supplied.has('worktreeBase')) draft.worktreeBase = integration
  const stored = read() || {}
  const recalledFields = []
  for (const field of REMEMBERED) {
    if (supplied.has(field)) continue
    if (field === 'cwd' && task?.project_id != null) continue
    if (field !== 'provider' && field !== 'cwd'
      && (stored.provider || DEFAULT_PROVIDER) !== (draft.provider || DEFAULT_PROVIDER)) continue
    if (!usableStored(field, stored[field])) continue
    draft[field] = Array.isArray(stored[field]) ? [...stored[field]] : stored[field]
    recalledFields.push(field)
  }
  if (!supplied.has('one_shot')) {
    draft.one_shot = rememberedAutoClose()
    if (!draft.one_shot) recalledFields.push('one_shot')
  }
  return { draft: withProvider(draft), recalled: recalledFields.length > 0, recalledFields }
}

export function readArmProposal(task) {
  return api.get(`/tasks/${task.id}/arm-proposal`).catch(error => {
    if (error.status === 404) return null
    throw error
  })
}

export async function readArmSources(task) {
  const [proposal, history, branches] = await Promise.all([
    readArmProposal(task),
    api.get(`/tasks/${task.id}/runs`),
    task.feature_id == null ? null : api.get(`/features/${task.feature_id}/branches`),
  ])
  return { proposal, lastRun: history?.runs?.[0] || null, integration: branches?.integration?.name || '' }
}

function withProvider(draft) {
  draft.provider ||= DEFAULT_PROVIDER
  return draft
}

export function seededArmDraft(task) {
  return prefilledArmDraft(task)
}

/** The working directory a task's project seeds, or null to leave it alone.
 *
 * `null` for a task with no project — the recalled cwd stands. A project whose
 * repo is not listed seeds `''` (the server working directory) rather than
 * the recall, which would be a guess about a different task's repo.
 */
export function projectCwd(task, projects) {
  if (task?.project_id == null) return null
  const repo = (projects || []).find(p => p.id === task.project_id)
  return repo?.path || ''
}

function trimSlash(path) {
  return String(path || '').replace(/\/+$/, '')
}

/** Is `cwd` the repo at `root`, or somewhere inside it? */
export function cwdWithin(cwd, root) {
  const dir = trimSlash(cwd)
  const base = trimSlash(root)
  return !!dir && !!base && (dir === base || dir.startsWith(`${base}/`))
}

/** Reset a recalled draft back to what a first-ever arm would have shown. */
export function blankArmDraft(task) {
  return withProvider(armDraft({ ...task, armed: null }))
}

export { KEY as ARM_PREFS_KEY, REMEMBERED as ARM_REMEMBERED_FIELDS }

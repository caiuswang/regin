import { computed, ref } from 'vue'
import api from '../api'
import {
  CUSTOM_MODEL, DEFAULT_PROVIDER, declares, launchDeclared, useLaunchProviders,
} from './useLaunchProviders.js'
import { formatter } from '../i18n/active.js'
import {
  settleVocabulary, showsEffort, TURN_OPTION_FIELDS, turnOptionChoices, turnOptionValues,
} from '../utils/launchVocabulary.js'

export { CUSTOM_MODEL, DEFAULT_PROVIDER, declares }

const LAUNCH_MODES = ['sdk', 'tmux']

export function workspaceLabel(w) {
  return formatter().t('pipeline.use_task_arm.workspace_label', { name: w.name, n: w.repos }, w.repos)
}

function samePath(a, b) {
  const trim = p => String(p || '').replace(/\/+$/, '')
  return !!a && !!b && trim(a) === trim(b)
}

/** Every skill a task was armed with, in invocation order. */
export function armedSkills(skill) {
  if (!skill?.name) return []
  return [skill.name, ...(skill.also || [])]
}

/** A draft seeded from whatever the task was last armed with.
 *
 * Read off the task's PENDING ATTEMPT, not the task: an attempt is what spends
 * the parameters, and re-arming replaces that one row rather than editing a
 * column two attempts would have had to share.
 */
export function armDraft(task) {
  const armed = task?.armed || {}
  const params = armed.params || {}
  const worktree = params.worktree || {}
  const skill = params.skill || {}
  return {
    // Ordered: the first opens the run as its slash command, the rest are
    // named after it — so selection order is part of the value.
    skills: armedSkills(skill),
    skillChoice: skill.id ? { name: skill.name, id: skill.id, cwd: skill.cwd } : null,
    skillArgs: skill.args || '',
    // '' until a source names one, so the prefill can tell "unset" from a
    // pick; `prefilledArmDraft` settles it to DEFAULT_PROVIDER.
    provider: params.provider || '',
    cwd: params.cwd || '',
    model: params.model || '',
    modelCustom: '',
    permission_mode: params.permission_mode || '',
    effort: params.effort || '',
    ...Object.fromEntries(TURN_OPTION_FIELDS.map(key => [key, params[key] || ''])),
    // Auto close is the default (F167 B): only an explicit false opts out.
    one_shot: params.one_shot !== false,
    useWorktree: !!worktree.branch,
    worktreeBranch: worktree.branch || '',
    worktreeBase: worktree.base || '',
    autorun: !!armed.autorun,
    // '' is the SDK default, so an unset launch stays empty for R4b's
    // first-non-empty-wins fill and only an explicit tmux carries over.
    launch: params.launch === 'tmux' ? 'tmux' : '',
  }
}

function chosenModel(draft) {
  return draft.model === CUSTOM_MODEL ? draft.modelCustom.trim() : draft.model
}

// Invariant 4: a field the provider does not declare for the chosen launch
// mode is not sent at all — an absent key is the only honest way to say "this
// provider has no such setting".
export function armBody(draft, row) {
  const body = {
    provider: draft.provider || DEFAULT_PROVIDER,
    cwd: draft.cwd,
    one_shot: draft.one_shot,
    autorun: draft.autorun,
  }
  const launch = draft.launch || 'sdk'
  if (declares(row, 'model', launch)) body.model = chosenModel(draft)
  if (declares(row, 'permission_mode', launch)) body.permission_mode = draft.permission_mode
  if (showsEffort(row, chosenModel(draft), launch)) body.effort = draft.effort
  for (const field of TURN_OPTION_FIELDS) {
    if (turnOptionValues(row, field, launch).length) body[field] = draft[field] || undefined
  }
  if (launchDeclared(row, launch)) body.launch = launch
  if (draft.useWorktree && draft.worktreeBranch.trim()) {
    body.worktree = {
      branch: draft.worktreeBranch.trim(),
      base: draft.worktreeBase || '',
    }
  }
  const [first, ...also] = draft.skills
  if (first) {
    body.skill = { name: first, args: draft.skillArgs.trim() }
    if (body.provider === 'codex' && draft.skillChoice?.name === first) {
      body.skill.id = draft.skillChoice.id
    }
    if (also.length) body.skill.also = also
  }
  return body
}

/**
 * useTaskArm — the arm sheet's server-side halves: what the install offers,
 * and what it says about a payload.
 *
 * The menus come from `/agent-runs/launch-options` for the same reason the
 * launch sheet's do: models, permission modes and efforts describe the install
 * this browser is driving, and a hardcoded list drifts from it silently.
 */
export function useTaskArm() {
  const options = ref(null)
  const loading = ref(true)
  const error = ref('')
  const saving = ref(false)
  const armError = ref(null)
  // Read off the repo the run will start in, not off regin's own deployments:
  // a skill only some other repo carries is a slash command nobody answers.
  const skillCatalog = ref([])
  const skillsLoaded = ref(false)
  const skillsLoading = ref(false)
  const skillsError = ref('')
  let skillsAsked = 0
  let codexCwd = ''

  async function loadOptions() {
    loading.value = true
    error.value = ''
    try {
      options.value = await api.get('/agent-runs/launch-options')
    } catch (e) {
      error.value = e?.message || formatter().t('pipeline.use_task_arm.options_failed')
    } finally {
      loading.value = false
    }
  }

  // A draft recalled from the LAST arm may name a repo, permission mode or
  // effort this install no longer offers — the menus describe the server, and
  // it can change under a remembered pick. Dropping those three back to the
  // server default is the honest read of a stale preset: `permission_mode` and
  // `effort` would be refused outright by `lib/tasks/arm.py`, and a stale `cwd`
  // would aim the run at a directory nobody chose. Applied only to a recalled
  // draft — a value the TASK itself carries is a deliberate pick that must keep
  // showing, stale or not.
  function pruneUnlisted(draft, recalledFields = null) {
    const recalled = field => !recalledFields || recalledFields.includes(field)
    if (recalled('provider') && providers.value.length && !providerRow(draft.provider)) {
      draft.provider = DEFAULT_PROVIDER
      draft.model = ''
    }
    const cwds = [...workspaceRoots.value, ...(options.value?.cwds || [])]
    if (recalled('cwd') && draft.cwd && !cwds.includes(draft.cwd)) draft.cwd = ''
    settleDraftVocabulary(draft)
  }

  // I6: a provider, model or launch-mode switch clears what the new choice
  // does not declare, rather than arming a value the server would refuse.
  function settleDraftVocabulary(draft) {
    const row = providerRow(draft.provider)
    for (const key of TURN_OPTION_FIELDS) {
      if (row && !turnOptionValues(row, key, draft.launch || 'sdk').includes(draft[key])) draft[key] = ''
    }
    Object.assign(draft, settleVocabulary(row, {
      model: chosenModel(draft),
      effort: draft.effort,
      permission_mode: draft.permission_mode,
      mode: draft.launch || 'sdk',
    }))
  }

  // What the task was armed with may be a model id the alias menu does not
  // carry; adopting it into the custom slot keeps it visible instead of
  // silently resetting the picker to the default.
  function adoptUnlisted(draft) {
    const models = providerModels(draft.provider)
    if (draft.model && !models.includes(draft.model)) {
      draft.modelCustom = draft.model
      draft.model = CUSTOM_MODEL
    }
  }

  // A cwd change can land after a newer one was asked for; only the latest
  // answer may describe the menu.
  // Keyed on the provider too: each CLI reads its own skill dirs, so a skill
  // claude resolves can be a dead slash command under kimi.
  async function loadDraftSkills(draft) {
    const { cwd, provider } = draft
    const branch = draft.useWorktree ? draft.worktreeBranch.trim() : ''
    const asked = ++skillsAsked
    skillsLoaded.value = false
    skillsLoading.value = true
    skillsError.value = ''
    const params = new URLSearchParams()
    if (cwd) params.set('cwd', cwd)
    else if (provider === 'codex') params.set('server_cwd', '1')
    if (provider) params.set('provider', provider)
    if (provider === 'codex' && branch) params.set('branch', branch)
    const query = params.toString() ? `?${params}` : ''
    try {
      const res = await api.get(`/agent-runs/skill-options${query}`)
      if (asked !== skillsAsked) return
      skillCatalog.value = res?.skills || []
      if (provider === 'codex') {
        // A Codex id pins both the skill revision and its effective worktree.
        const previous = draft.skillChoice?.cwd || codexCwd
        codexCwd = res.cwd
        if (previous && previous !== codexCwd) {
          const selected = skillCatalog.value.find(skill => skill.name === draft.skills[0])
          draft.skillChoice = selected ? { name: selected.name, id: selected.id, cwd: codexCwd } : null
        }
      }
      skillsLoaded.value = true
    } catch (error) {
      if (asked === skillsAsked) skillsError.value = error.message
    } finally {
      if (asked === skillsAsked) skillsLoading.value = false
    }
  }

  const skillNames = computed(() => new Set(skillCatalog.value.map(s => s.name)))

  // Only a REMEMBERED pick is dropped: it was another task's, and in a repo
  // that lacks it would open the run with a dead slash command. A skill the
  // task itself carries stays, flagged, since someone chose it for this task.
  // A catalog that failed to load proves nothing missing, so nothing is dropped.
  function pruneUnavailableSkills(draft) {
    if (!skillsLoaded.value) return
    draft.skills = draft.skills.filter(name => skillNames.value.has(name))
  }

  function skillMissing(name) {
    return skillsLoaded.value && !skillNames.value.has(name)
  }

  const {
    providers, providerRow, providerOptions, providerModels, modelOptions,
    effortOptions: providerEffortOptions, permissionModes, defaultPermissionMode,
  } = useLaunchProviders(options)

  function launchOptions(id) {
    const { t } = formatter()
    const row = providerRow(id)
    return LAUNCH_MODES.filter(mode => launchDeclared(row, mode)).map(mode => {
      const name = row?.labels?.[mode] || (mode === 'sdk' ? 'SDK' : mode)
      return {
        value: mode === 'sdk' ? '' : mode,
        label: mode === 'sdk' ? t('pipeline.use_task_arm.launch_default', { name }) : name,
        hint: t(`pipeline.use_task_arm.launch_hint.${mode}`),
      }
    })
  }

  const workspaces = computed(() => options.value?.workspaces || [])
  const workspaceRoots = computed(() => workspaces.value.map(w => w.root_path))

  // A workspace whose root is itself a registered repo is offered once, under
  // the workspace label, so the menu never lists the same directory twice.
  const cwdOptions = computed(() => [
    { value: '', label: formatter().t('pipeline.use_task_arm.server_cwd') },
    ...workspaces.value.map(w => ({ value: w.root_path, label: workspaceLabel(w) })),
    ...(options.value?.cwds || [])
      .filter(p => !workspaceRoots.value.includes(p))
      .map(p => ({ value: p, label: p })),
  ])

  // Said before the run, not after: `check_target` refuses a worktree here
  // anyway, but only once the operator has pressed Arm.
  function worktreeBlocked(cwd) {
    const root = workspaces.value.find(w => samePath(w.root_path, cwd))
    return root && !root.is_git ? formatter().t('pipeline.use_task_arm.non_git_root') : ''
  }
  function modeOptions(providerId) {
    const cfg = defaultPermissionMode(providerId)
    return [
      {
        value: '',
        label: cfg === 'default'
          ? formatter().t('pipeline.use_task_arm.use_server_setting')
          : formatter().t('common.launch.use_server_setting_of', { configured: cfg }),
      },
      ...permissionModes(providerId).map(m => ({ value: m, label: m })),
    ]
  }

  function effortOptions(draft) {
    return providerEffortOptions(draft.provider, chosenModel(draft))
  }

  function effortShown(draft) {
    return showsEffort(providerRow(draft.provider), chosenModel(draft), draft.launch || 'sdk')
  }

  function turnOptions(draft, field) {
    const values = turnOptionValues(providerRow(draft.provider), field, draft.launch || 'sdk')
    return values.length ? turnOptionChoices(formatter().t, values, field) : []
  }

  async function arm(task, draft) {
    if (saving.value) return false
    saving.value = true
    try {
      const body = armBody(draft, providerRow(draft.provider))
      if (body.provider === 'codex' && body.skill && !body.skill.id) {
        body.skill.id = skillCatalog.value.find(skill => skill.name === body.skill.name)?.id
      }
      const result = await api.post(`/tasks/${task.id}/arm`, body)
      if (result.ok === false) {
        armError.value = { message: result.msg || formatter().t('pipeline.use_task_arm.refused'), field: result.body?.field || '' }
        return false
      }
      armError.value = null
      return true
    } catch (error) {
      armError.value = { message: error.message, field: '' }
      return false
    } finally {
      saving.value = false
    }
  }

  return {
    options, loading, error, saving, armError,
    skillCatalog, skillsLoaded, skillsLoading, skillsError, loadDraftSkills, pruneUnavailableSkills, skillMissing,
    cwdOptions, modeOptions, modelOptions, effortOptions, worktreeBlocked,
    providers, providerRow, providerOptions, launchOptions,
    effortShown, settleDraftVocabulary, turnOptions,
    loadOptions, adoptUnlisted, pruneUnlisted, arm,
  }
}

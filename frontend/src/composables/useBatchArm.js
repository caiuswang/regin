import { computed, reactive, ref, shallowReactive, shallowRef } from 'vue'
import api from '../api'
import { armBody, armDraft, DEFAULT_PROVIDER, useTaskArm } from './useTaskArm.js'
import {
  prefilledArmDraft, projectCwd, proposalAttempt, readArmSources, rememberedAutoClose, rememberBatchArm,
} from './useArmPrefs.js'
import { formatter } from '../i18n/active.js'
import { useProjects } from './useProjects.js'

export function useBatchArm(tasks, accepted, sliceFeatureId) {
  const rows = shallowRef([])
  const loading = ref(true)
  const saving = ref(false)
  const error = ref('')
  const submitError = ref('')
  const { items: projects, ensure, load: loadProjects, error: projectsError } = useProjects()
  const fromSlices = sliceFeatureId != null
  const refused = () => formatter().t('pipeline.use_task_arm.refused')
  const cleared = () => formatter().t('pipeline.batch_arm.cleared')

  async function prepare() {
    loading.value = true
    error.value = ''
    try {
      await (projectsError.value ? loadProjects() : ensure())
      if (projectsError.value) throw new Error(projectsError.value)
      rows.value = await Promise.all(tasks.map(prepareRow))
    } catch (e) {
      error.value = e.message || String(e)
    } finally {
      loading.value = false
    }
  }

  async function prepareRow(task) {
    const arm = useTaskArm()
    const higher = fromSlices
      ? { proposal: await api.get(`/tasks/${task.id}/arm-proposal`) }
      : task.armed?.params ? {} : await readArmSources(task)
    const { proposal, lastRun } = higher
    const attempt = proposalAttempt(proposal)
    const seeded = fromSlices
      ? { draft: armDraft({ armed: attempt }), recalledFields: [] }
      : prefilledArmDraft(task, higher)
    const draft = reactive(seeded.draft)
    if (fromSlices) {
      draft.provider ||= DEFAULT_PROVIDER
      draft.one_shot = rememberedAutoClose()
    }
    const row = shallowReactive({ task, draft, arm, refusal: null, notice: '' })
    await arm.loadOptions()
    if (arm.error.value) throw new Error(arm.error.value)
    if (!task.armed?.params && !Object.hasOwn(lastRun?.params || {}, 'cwd') && !Object.hasOwn(attempt?.params || {}, 'cwd')) {
      const cwd = projectCwd(task, projects.value)
      if (cwd !== null) draft.cwd = cwd
    }
    const before = JSON.stringify(draft)
    arm.pruneUnlisted(draft, seeded.recalledFields)
    if (!arm.launchOptions(draft.provider).some(o => o.value === draft.launch)) draft.launch = ''
    if (before !== JSON.stringify(draft)) row.notice = cleared()
    arm.adoptUnlisted(draft)
    await arm.loadSkills(draft.cwd, draft.provider)
    if (seeded.recalledFields.includes('skills')) {
      const count = draft.skills.length
      arm.pruneUnavailableSkills(draft)
      if (draft.skills.length !== count) row.notice = cleared()
    }
    return row
  }

  const ready = computed(() => !loading.value && !saving.value && !error.value && rows.value.length > 0
    && rows.value.every(({ arm }) => !arm.loading.value && !arm.error.value)
    && (fromSlices || rows.value.every(({ arm, draft }) => arm.skillsLoaded.value
      && !arm.skillsLoading.value && !arm.skillsError.value && !draft.skills.some(arm.skillMissing))))

  function changeShared(field, value) {
    if (saving.value) return
    for (const row of rows.value) {
      const { draft, arm } = row
      if (field === 'provider' && draft.provider !== value) {
        draft.model = ''
        draft.modelCustom = ''
        row.notice = cleared()
      }
      draft[field] = Array.isArray(value) ? [...value] : value
      const before = JSON.stringify([draft.effort, draft.permission_mode, draft.launch])
      if (!arm.launchOptions(draft.provider).some(o => o.value === draft.launch)) draft.launch = ''
      arm.settleDraftVocabulary(draft)
      if (before !== JSON.stringify([draft.effort, draft.permission_mode, draft.launch])) row.notice = cleared()
    }
  }

  async function submitSlices(pending) {
    const items = pending.map(({ task, draft, arm }) => ({
      task_id: task.id, ...armBody(draft, arm.providerRow(draft.provider)),
    }))
    const result = await api.post(`/features/${sliceFeatureId}/arm-slices`, { items })
    if (result.ok === false) throw new Error(result.msg || refused())
    const armed = new Set(result.armed)
    const refusals = new Map(result.refused.map(({ task_id, reason, field }) =>
      [task_id, { message: reason, field }]))
    for (const row of pending) {
      if (!armed.has(row.task.id)) row.refusal = refusals.get(row.task.id) || { message: refused() }
    }
    return pending.filter(row => armed.has(row.task.id))
  }

  async function submitTasks(pending) {
    const successes = []
    for (const row of pending) {
      if (await row.arm.arm(row.task, row.draft)) successes.push(row)
      else row.refusal = row.arm.armError.value || { message: refused() }
    }
    return successes
  }

  async function submit() {
    if (!ready.value) return false
    saving.value = true
    submitError.value = ''
    const pending = rows.value
    try {
      const successes = await (fromSlices ? submitSlices(pending) : submitTasks(pending))
      const ids = successes.map(row => row.task.id)
      rows.value = pending.filter(row => !ids.includes(row.task.id))
      if (ids.length) {
        if (!fromSlices) rememberBatchArm(successes.map(row => row.draft), pending.map(row => row.draft))
        accepted(ids)
      }
      return !rows.value.length
    } catch (e) {
      submitError.value = e.message || String(e)
      return false
    } finally {
      saving.value = false
    }
  }
  return { rows, loading, error, saving, submitError, prepare, submit, ready, changeShared }
}

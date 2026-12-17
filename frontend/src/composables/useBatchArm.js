import { computed, onScopeDispose, reactive, ref, shallowReactive, shallowRef, watch } from 'vue'
import { useTaskArm } from './useTaskArm.js'
import { prefilledArmDraft, projectCwd, proposalAttempt, readArmSources, rememberBatchArm } from './useArmPrefs.js'
import { formatter } from '../i18n/active.js'
import { useProjects } from './useProjects.js'

export function useBatchArm(tasks, accepted) {
  const rows = shallowRef([])
  const loading = ref(true)
  const saving = ref(false)
  const error = ref('')
  const { items: projects, ensure, error: projectsError } = useProjects()
  let stops = []
  onScopeDispose(() => stops.forEach(stop => stop()))
  async function prepare() {
    loading.value = true
    error.value = ''
    stops.forEach(stop => stop())
    stops = []
    try {
      await ensure()
      if (projectsError.value) throw new Error(projectsError.value)
      const prepared = await Promise.all(tasks.map(async task => {
        const arm = useTaskArm()
        const higher = task.armed?.params ? {} : await readArmSources(task)
        const seeded = prefilledArmDraft(task, higher)
        const draft = reactive(seeded.draft)
        const row = shallowReactive({ task, draft, arm, reason: '', notice: '' })
        await arm.loadOptions()
        if (arm.error.value) throw new Error(arm.error.value)
        if (!task.armed?.params && !Object.hasOwn(higher.lastRun?.params || {}, 'cwd') && !Object.hasOwn(proposalAttempt(higher.proposal)?.params || {}, 'cwd')) {
          const cwd = projectCwd(task, projects.value)
          if (cwd !== null) draft.cwd = cwd
        }
        const before = JSON.stringify(draft)
        arm.pruneUnlisted(draft, seeded.recalledFields)
        if (!arm.launchOptions(draft.provider).some(o => o.value === draft.launch)) draft.launch = ''
        if (before !== JSON.stringify(draft)) row.notice = formatter().t('pipeline.batch_arm.cleared')
        arm.adoptUnlisted(draft)
        await arm.loadDraftSkills(draft)
        if (seeded.recalledFields.includes('skills')) arm.pruneUnavailableSkills(draft)
        stops.push(watch(() => [draft.cwd, draft.provider,
          draft.provider === 'codex' && draft.useWorktree && draft.worktreeBranch.trim()],
        () => arm.loadDraftSkills(draft), { flush: 'sync' }))
        return row
      }))
      rows.value = prepared
    } catch (e) { error.value = e.message || String(e) }
    finally { loading.value = false }
  }
  const ready = computed(() => !loading.value && !saving.value && !error.value && rows.value.length > 0
    && rows.value.every(({ arm, draft }) => !arm.loading.value && !arm.error.value && arm.skillsLoaded.value
      && !arm.skillsLoading.value && !arm.skillsError.value && !draft.skills.some(arm.skillMissing)))

  function changeShared(field, value) {
    if (saving.value) return
    for (const row of rows.value) {
      const { draft, arm } = row
      if (field === 'provider' && draft.provider !== value) {
        draft.model = ''
        draft.modelCustom = ''
        draft.skills = []
        row.notice = formatter().t('pipeline.batch_arm.cleared')
      }
      draft[field] = Array.isArray(value) ? [...value] : value
      const before = JSON.stringify([draft.effort, draft.permission_mode, draft.launch])
      if (!arm.launchOptions(draft.provider).some(o => o.value === draft.launch)) draft.launch = ''
      arm.settleDraftVocabulary(draft)
      if (before !== JSON.stringify([draft.effort, draft.permission_mode, draft.launch])) row.notice = formatter().t('pipeline.batch_arm.cleared')
    }
  }
  async function submit() {
    if (!ready.value) return
    saving.value = true
    const successes = []
    const submitted = rows.value.map(r => r.draft)
    try {
      for (const row of [...rows.value]) {
        try {
          if (!await row.arm.arm(row.task, row.draft)) {
            row.reason = row.arm.armError.value?.message || 'Arm refused'
            continue
          }
          successes.push(row.draft)
          rows.value = rows.value.filter(r => r.task.id !== row.task.id)
          accepted(row.task.id)
        } catch (e) { row.reason = e.message || String(e) }
      }
      if (successes.length) rememberBatchArm(successes, submitted)
    } finally { saving.value = false }
  }
  return { rows, loading, error, saving, prepare, submit, ready, changeShared }
}

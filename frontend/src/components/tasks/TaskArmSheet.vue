<script setup>
import { TURN_OPTION_FIELDS } from '../../utils/launchVocabulary.js'
// Arming is the privileged step: this form is the only thing in the browser
// that may write a task's execution parameters, and its fields are exactly the
// arm allowlist. The menus are served, not hardcoded — models, permission
// modes, efforts and repos describe the install this page is driving.
import { computed, onMounted, reactive, ref, watch } from 'vue'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'
import Dialog from '../ui/Dialog.vue'
import Input from '../ui/Input.vue'
import LaunchWorktreeFields from '../live/LaunchWorktreeFields.vue'
import Select from '../ui/Select.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import PlSlot from '../pipeline/PlSlot.vue'
import TaskArmSkills from './TaskArmSkills.vue'
import LaunchPromptDetails from './LaunchPromptDetails.vue'
import { CUSTOM_MODEL, declares, useTaskArm } from '../../composables/useTaskArm.js'
import api from '../../api'
import {
  blankArmDraft, cwdWithin, forgetArm, hasRecalledValues, prefilledArmDraft,
  projectCwd, proposalAttempt, rememberArm, seededArmDraft, readArmSources,
} from '../../composables/useArmPrefs.js'
import { useProjects } from '../../composables/useProjects.js'
import { ADD_PROJECT_VALUE, withAddProject } from '../../composables/useAddProject.js'
import AddProjectDialog from '../projects/AddProjectDialog.vue'
import { useFlash } from '../../composables/useFlash.js'
import { taskTitle } from '../../utils/taskTitle.js'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  task: { type: Object, required: true },
})
const emit = defineEmits(['close', 'armed'])
const { t } = useI18n()

const {
  options, loading, error, saving, armError,
  skillCatalog, skillsLoaded, skillsLoading, skillsError, loadDraftSkills, pruneUnavailableSkills, skillMissing,
  cwdOptions, modeOptions, modelOptions, effortOptions, worktreeBlocked,
  providerRow, providerOptions, launchOptions, effortShown, settleDraftVocabulary, turnOptions,
  loadOptions, adoptUnlisted, pruneUnlisted, arm,
} = useTaskArm()

const { items: projects, ensure: ensureProjects, error: projectError, byId } = useProjects()

const seeded = seededArmDraft(props.task)
const armCount = ref(0)
const previewKey = computed(() => JSON.stringify([
  armCount.value, props.task?.armed?.id, props.task?.armed?.params]))
const draft = reactive(seeded.draft)
// Surfaced, never silent. Arming is the one browser write that sets execution
// parameters, so a form filled from another task's pick has to say so — an
// operator who cannot see that `bypassPermissions` was carried over would arm
// it by pressing the button they always press.
const recalled = ref(seeded.recalled)
let recalledFields = seeded.recalledFields

// The last attempt's cwd outranks the project's (R4b): it is where this very
// task last ran, not a default for its filing.
const attemptCwd = ref('')
let higher = {}
// The form stays hidden until sources 2 and 3 have answered — they replace the
// draft wholesale, and anything typed before they land would be overwritten —
// and until the first skill menu has pruned the recalled skills, or Arm could
// send a remembered skill the run's directory lacks.
const prefilling = ref(true)
const prefillError = ref('')
const vocabularyNote = ref('')

// Seeded after the recall banner is settled: a cwd that came from the task's
// own project is not a carry-over from another task, and must not raise it.
function seedProjectCwd() {
  if (props.task?.armed?.params || attemptCwd.value) return
  if (Object.hasOwn(proposalAttempt(higher.proposal)?.params || {}, 'cwd')
    || Object.hasOwn(higher.lastRun?.params || {}, 'cwd')) return
  const cwd = projectCwd(props.task, projects.value)
  if (cwd !== null) draft.cwd = cwd
}

// A feature's task forks from the feature's integration branch; any other
// base can lack the feature's code entirely.
const featureIntegration = ref('')
// Said, never silent: the worktree picker swaps a base its repo does not list
// for the default, which is exactly the fork that lacks the feature's code.
const baseNote = computed(() => {
  const name = featureIntegration.value
  if (!draft.useWorktree || !name || draft.worktreeBase === name) return ''
  return t('pipeline.task_arm_sheet.base_note', {
    name, base: draft.worktreeBase || t('pipeline.task_arm_sheet.default_base'),
  })
})


async function layerHigherSources() {
  if (props.task?.armed?.params || props.task?.id == null) return
  const { proposal, lastRun, integration } = await readArmSources(props.task)
  featureIntegration.value = integration
  if (!proposal && !lastRun && !integration) return
  higher = { proposal, lastRun, integration }
  const seeded = prefilledArmDraft(props.task, higher)
  Object.assign(draft, seeded.draft)
  recalled.value = seeded.recalled
  recalledFields = seeded.recalledFields
  attemptCwd.value = lastRun?.params?.cwd || ''
}

// Registered in setup so it stops with the sheet; it starts answering only
// after mount, whose own load has already read the first cwd.
let skillsFollowCwd = false
const skillBranch = computed(() => draft.provider === 'codex' && draft.useWorktree
  ? draft.worktreeBranch.trim() : '')
watch(() => [draft.cwd, draft.provider, skillBranch.value], () => {
  if (skillsFollowCwd) refreshSkills()
}, { flush: 'sync' })

async function refreshSkills() {
  await loadDraftSkills(draft)
  if (!skillsLoaded.value || draft.provider === 'codex') return
  const before = draft.skills.length
  pruneUnavailableSkills(draft)
  if (before !== draft.skills.length) vocabularyNote.value = t('pipeline.task_arm_sheet.incompatible_cleared')
}

function settleVocabulary() {
  const before = JSON.stringify([draft.effort, draft.permission_mode])
  settleDraftVocabulary(draft)
  if (before !== JSON.stringify([draft.effort, draft.permission_mode])) {
    vocabularyNote.value = t('pipeline.task_arm_sheet.incompatible_cleared')
  }
}

// Launch modes follow the selected provider capabilities.
const provider = computed(() => providerRow(draft.provider))
const shows = field => (field === 'effort'
  ? effortShown(draft)
  : declares(provider.value, field, draft.launch || 'sdk'))
const launchChoices = computed(() => launchOptions(draft.provider))
const missingBinary = computed(() => provider.value && !provider.value.available
  ? provider.value.binary || provider.value.id : '')

// A model is one CLI's id, so a switch drops it rather than send `opus` to
// kimi; a launch mode the new provider does not declare goes back to its
// structured channel.
watch(() => draft.provider, () => {
  if (prefilling.value) return
  draft.model = ''
  draft.modelCustom = ''
  if (!launchChoices.value.some(o => o.value === draft.launch)) draft.launch = ''
  settleVocabulary()
})
// Efforts are per model and fields per launch mode, so either change can
// strand a value the new choice does not declare.
watch(() => [draft.model, draft.modelCustom, draft.launch], () => {
  if (!prefilling.value) settleVocabulary()
})

onMounted(prepare)

async function prepare() {
  prefilling.value = true
  prefillError.value = ''
  try {
    await settleDraft()
  } catch (error) {
    prefillError.value = error.message
  } finally {
    prefilling.value = false
    skillsFollowCwd = true
  }
}

async function settleDraft() {
  await Promise.all([loadOptions(), ensureProjects(), layerHigherSources()])
  if (props.task.project_id != null && projectError.value) throw new Error(projectError.value)
  if (recalled.value) {
    const before = JSON.stringify(draft)
    pruneUnlisted(draft, recalledFields)
    if (before !== JSON.stringify(draft)) vocabularyNote.value = t('pipeline.task_arm_sheet.incompatible_cleared')
    recalled.value = hasRecalledValues(draft)
  }
  seedProjectCwd()
  adoptUnlisted(draft)
  settleVocabulary()
  await loadDraftSkills(draft)
  if (recalledFields.includes('skills')) {
    const before = draft.skills.length
    pruneUnavailableSkills(draft)
    if (before !== draft.skills.length) vocabularyNote.value = t('pipeline.task_arm_sheet.incompatible_cleared')
    recalled.value = hasRecalledValues(draft)
  }
}

// Reset drops only what the prefs carried: the plan and the history are this
// task's own, so they come straight back.
function resetDraft() {
  forgetArm()
  Object.assign(draft, blankArmDraft(props.task),
                prefilledArmDraft({ ...props.task, armed: null }, higher).draft)
  recalled.value = false
  seedProjectCwd()
}

const projectRepo = computed(() => byId(props.task?.project_id))

// Offered even when `repo_paths` does not list them: a Select whose value is
// not among its options renders blank, and hides where the run will go.
const cwdChoices = computed(() => {
  const listed = new Set(cwdOptions.value.map(o => o.value))
  const extra = [...new Set([draft.cwd, projectRepo.value?.path])]
    .filter(path => path && !listed.has(path))
  return [...cwdOptions.value, ...extra.map(path => ({ value: path, label: path }))]
})

const addingProject = ref(false)
const cwdModel = computed({
  get: () => draft.cwd,
  set: (v) => { if (v === ADD_PROJECT_VALUE) addingProject.value = true; else draft.cwd = v },
})
async function projectAdded(added) {
  await loadOptions()
  draft.cwd = added.cwd
}

// A note, never a refusal: one run has one directory, and a step of a
// multi-repo feature may legitimately run somewhere its filing does not say.
const cwdMismatch = computed(() => {
  const repo = projectRepo.value
  if (!repo?.path || cwdWithin(draft.cwd, repo.path)) return ''
  return t('pipeline.task_arm_sheet.cwd_mismatch', {
    name: repo.name, cwd: draft.cwd || t('pipeline.task_arm_sheet.server_cwd'),
  })
})

const { flash } = useFlash()

const blocked = computed(() => saving.value || loading.value || prefilling.value || !!error.value
  || !!prefillError.value || !skillsLoaded.value || skillsLoading.value || draft.skills.some(skillMissing))

async function submit() {
  if (blocked.value) return
  if (!await arm(props.task, draft)) return
  armCount.value += 1
  rememberArm(draft)
  flash(t('pipeline.task_arm_sheet.armed_flash', { id: props.task.id }), 'success',
    { link: { to: `/tasks/${props.task.id}`, label: t('common.actions.open') } })
  emit('armed')
}
</script>

<template>
  <Dialog
    :open="true"
    :title="t('pipeline.task_arm_sheet.title')"
    :short-title="t('pipeline.task_arm_sheet.short_title')"
    :description="taskTitle(task)"
    :kicker="t('pipeline.task_arm_sheet.kicker', { id: task.id })"
    :hint="t('pipeline.task_arm_sheet.hint')"
    data-pl-part="dialog"
    data-testid="task-arm"
    @update:open="v => !v && emit('close')"
  >
    <template #mark><PlGlyph kind="dialog.arm" :scale="2" /></template>
    <div v-if="loading || prefilling" class="task-arm-note">{{ t('pipeline.task_arm_sheet.reading') }}</div>
    <div v-else-if="error || prefillError" class="live-launch-warn" data-testid="task-arm-error">
      {{ error || prefillError }}
      <Button @click="prepare">{{ t('common.actions.retry') }}</Button>
    </div>
    <fieldset v-else class="live-launch task-arm-fields" :disabled="saving" data-testid="task-arm-form">
      <p v-if="recalled" class="task-arm-recalled" data-pl-part="dialog-note" data-testid="task-arm-recalled">
        <span>{{ t('pipeline.task_arm_sheet.recalled') }}</span>
        <Button variant="ghost" size="sm" data-pl-part="key" data-testid="task-arm-reset" @click="resetDraft">
          {{ t('common.actions.reset') }}
        </Button>
      </p>

      <!-- Sections are display:contents here, so the form reads as the one
           column it always was; a theme may lay each out on its own grid. -->
      <div class="task-arm-sec" data-pl-part="dialog-section" data-pl-section="Where">
        <label class="live-launch-lbl" for="task-arm-cwd" data-pl-part="field-label">{{ t('pipeline.task_arm_sheet.cwd_label') }}</label>
        <Select
          id="task-arm-cwd"
          v-model="cwdModel"
          block
          :options="withAddProject(cwdChoices)"
          data-pl-part="input"
          data-testid="task-arm-cwd"
          :aria-label="t('pipeline.task_arm_sheet.cwd_aria')"
        />
        <p v-if="cwdMismatch" class="task-arm-note" role="status" data-testid="task-arm-cwd-mismatch">
          {{ cwdMismatch }}
        </p>

        <LaunchWorktreeFields
          v-model:enabled="draft.useWorktree"
          v-model:branch="draft.worktreeBranch"
          v-model:base="draft.worktreeBase"
          :cwd="draft.cwd"
          :blocked-reason="worktreeBlocked(draft.cwd)"
        />
        <p v-if="baseNote" class="task-arm-note" role="status" data-testid="task-arm-base-note">
          {{ baseNote }}
        </p>
      </div>

      <div class="task-arm-sec" data-pl-part="dialog-section" data-pl-section="Agent">
        <template v-if="providerOptions.length">
          <label class="live-launch-lbl" for="task-arm-provider" data-pl-part="field-label" data-pl-field="provider">{{ t('pipeline.task_arm_sheet.provider_label') }}</label>
          <Select
            id="task-arm-provider"
            v-model="draft.provider"
            block
            :options="providerOptions"
            data-pl-part="input"
            data-pl-field="provider"
            data-testid="task-arm-provider"
            :aria-label="t('pipeline.task_arm_sheet.provider_aria')"
          />
          <p v-if="missingBinary" class="task-arm-note" role="status" data-testid="task-arm-provider-missing">
            <i18n-t keypath="pipeline.task_arm_sheet.missing_binary" scope="global">
              <template #binary><code>{{ missingBinary }}</code></template>
            </i18n-t>
          </p>
        </template>

        <label v-if="shows('permission_mode')" class="live-launch-lbl" for="task-arm-mode" data-pl-part="field-label" data-pl-field="mode">{{ t('pipeline.task_arm_sheet.mode_label') }}</label>
        <Select
          v-if="shows('permission_mode')"
          id="task-arm-mode"
          v-model="draft.permission_mode"
          block
          :options="modeOptions(draft.provider)"
          data-pl-part="input"
          data-pl-field="mode"
          data-testid="task-arm-mode"
          :aria-label="t('pipeline.task_arm_sheet.mode_aria')"
        />

        <label v-if="shows('model')" class="live-launch-lbl" for="task-arm-model" data-pl-part="field-label" data-pl-field="model">{{ t('pipeline.task_arm_sheet.model_label') }}</label>
        <Select
          v-if="shows('model')"
          id="task-arm-model"
          v-model="draft.model"
          block
          :options="modelOptions(draft.provider)"
          data-pl-part="input"
          data-pl-field="model"
          data-testid="task-arm-model"
          :aria-label="t('pipeline.task_arm_sheet.model_aria')"
        />
        <Input
          v-if="shows('model') && draft.model === CUSTOM_MODEL"
          v-model="draft.modelCustom"
          data-pl-part="input"
          data-pl-field="custom"
          data-testid="task-arm-model-custom"
          :placeholder="t('pipeline.task_arm_sheet.model_custom_placeholder')"
          :aria-label="t('pipeline.task_arm_sheet.model_custom_aria')"
        />

        <label v-if="shows('effort')" class="live-launch-lbl" for="task-arm-effort" data-pl-part="field-label" data-pl-field="effort">{{ t('pipeline.task_arm_sheet.effort_label') }}</label>
        <Select
          v-if="shows('effort')"
          id="task-arm-effort"
          v-model="draft.effort"
          block
          :options="effortOptions(draft)"
          data-pl-part="input"
          data-pl-field="effort"
          data-testid="task-arm-effort"
          :aria-label="t('pipeline.task_arm_sheet.effort_aria')"
        />
        <template v-for="field in TURN_OPTION_FIELDS" :key="field">
          <template v-if="turnOptions(draft, field).length">
            <label class="live-launch-lbl" :for="`task-arm-${field}`" data-pl-part="field-label">
              {{ t(`sessions.session_config.keys.${field}`) }}
            </label>
            <Select
              :id="`task-arm-${field}`"
              v-model="draft[field]"
              :options="turnOptions(draft, field)"
              :data-testid="`task-arm-${field}`"
              data-pl-part="input"
              block
            />
          </template>
        </template>

        <TaskArmSkills
          v-model:skills="draft.skills"
          v-model:args="draft.skillArgs"
          v-model:choice="draft.skillChoice"
          :codex="draft.provider === 'codex'"
          :loaded="skillsLoaded"
          :catalog="skillCatalog"
          :missing="skillMissing"
          :cwd="draft.cwd"
          data-pl-part="skills"
          data-pl-field="skills"
        />
      </div>

      <div class="task-arm-sec" data-pl-part="dialog-section" data-pl-section="Finish">
        <label class="live-launch-lbl" for="task-arm-launch" data-pl-part="field-label">{{ t('pipeline.task_arm_sheet.launch_label') }}</label>
        <PlSlot
          id="task-arm-launch"
          v-model="draft.launch"
          name="ChoiceField"
          :options="launchChoices"
          data-testid="task-arm-launch"
          :aria-label="t('pipeline.task_arm_sheet.launch_aria')"
        />
        <p v-if="draft.launch === 'tmux' && options?.detached_detail" class="task-arm-note" data-testid="task-arm-launch-off">
          {{ t('pipeline.task_arm_sheet.tmux_refused', { detail: options.detached_detail }) }}
        </p>

        <label class="live-launch-check" data-pl-part="check">
          <Checkbox v-model="draft.one_shot" data-testid="task-arm-oneshot" />
          <span>{{ t('pipeline.task_arm_sheet.one_shot') }}</span>
        </label>
      </div>

      <!-- What the run is told under the parameters armed NOW; arming this
           form re-reads it. Collapsed and inline here, not the page's sheet:
           this form is already a dialog. -->
      <LaunchPromptDetails
        v-if="task.id != null"
        :task-id="task.id"
        :refresh-key="previewKey"
        data-testid="task-arm-preview"
      />

      <p v-if="vocabularyNote" role="status" class="task-arm-note">{{ vocabularyNote }}</p>
      <p v-if="skillsLoading" role="status" class="task-arm-note">{{ t('pipeline.task_arm_sheet.reading') }}</p>
      <p v-if="skillsError" role="alert" class="live-launch-warn">
        {{ skillsError }}
        <Button @click="refreshSkills">{{ t('common.actions.retry') }}</Button>
      </p>
      <p v-if="armError" class="live-launch-warn" role="alert" data-testid="task-arm-refusal">
        {{ armError.message }}
        <span v-if="armError.field"> {{ t('pipeline.task_arm_sheet.rejected_field') }} <code>{{ armError.field }}</code></span>
      </p>
      <!-- Arming still writes parameters with the SDK tier off — it is the run
           that would be refused, and saying so here is earlier than finding out
           from a 409. -->
      <p v-if="!options?.enabled" class="task-arm-note" data-testid="task-arm-sdk-off">
        <i18n-t keypath="pipeline.task_arm_sheet.sdk_off" scope="global">
          <template #flag><code>agent_sdk.enabled</code></template>
        </i18n-t>
      </p>
    </fieldset>

    <template #footer>
      <Button variant="ghost" data-pl-part="key" @click="emit('close')">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        :disabled="blocked"
        data-pl-part="key--primary"
        data-pl-mark="✦"
        data-testid="task-arm-submit"
        @click="submit"
      >
        {{ saving ? t('pipeline.task_arm_sheet.arming') : t('pipeline.task_arm_sheet.short_title') }}
      </Button>
    </template>
  </Dialog>
  <AddProjectDialog v-model:open="addingProject" @added="projectAdded" />
</template>

<style scoped>
.task-arm-fields { border: 0; padding: 0; margin: 0; min-width: 0; }
.task-arm-sec { display: contents; }

.task-arm-note {
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
}

.task-arm-recalled {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    flex-wrap: wrap;
    margin: 0 0 4px;
    padding: 8px 10px;
    border: 1px solid var(--color-info-soft);
    border-radius: var(--radius-md);
    background: var(--color-info-soft);
    font-size: 0.8125rem;
    line-height: 1.45;
    color: var(--color-info-strong);
}
</style>

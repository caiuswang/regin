<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Input from '../ui/Input.vue'
import Checkbox from '../ui/Checkbox.vue'
import Button from '../ui/Button.vue'
import Select from '../ui/Select.vue'
import AddProjectDialog from '../projects/AddProjectDialog.vue'
import { armBody } from '../../composables/useTaskArm.js'
import { cwdWithin } from '../../composables/useArmPrefs.js'
import { useProjects } from '../../composables/useProjects.js'
import { ADD_PROJECT_VALUE, withAddProject } from '../../composables/useAddProject.js'
import { taskTitle } from '../../utils/taskTitle.js'

const props = defineProps({
  row: { type: Object, required: true },
  disabled: { type: Boolean, default: false },
})
const { t } = useI18n()
const { items: projects } = useProjects()
const { task, draft, arm } = props.row
const addingProject = ref(false)
const repository = computed(() => projects.value.reduce((closest, project) =>
  cwdWithin(draft.cwd, project.path) && (!closest || project.path.length > closest.path.length)
    ? project : closest, null))
const cwdChoices = computed(() => {
  const choices = new Map(arm.cwdOptions.value.map(choice => [choice.value, choice]))
  for (const { path, name } of projects.value) choices.set(path, { value: path, label: name })
  if (!choices.has(draft.cwd)) choices.set(draft.cwd, { value: draft.cwd, label: draft.cwd })
  return withAddProject([...choices.values()])
})
const missing = computed(() => draft.skills.filter(arm.skillMissing))

watch(() => [
  draft.cwd, draft.provider,
  draft.provider === 'codex' && draft.useWorktree ? draft.worktreeBranch.trim() : '',
], refreshSkills, { flush: 'sync' })

function refreshSkills() {
  return arm.loadDraftSkills(draft)
}

function selectCwd(value) {
  if (props.disabled) return
  if (value === ADD_PROJECT_VALUE) addingProject.value = true
  else draft.cwd = value
}

function projectAdded({ cwd }) {
  draft.cwd = cwd
  arm.loadOptions()
}
</script>

<template>
  <fieldset :data-testid="`batch-arm-row-${task.id}`" class="batch-row" data-pl-part="batch-arm-row">
    <legend>#{{ task.id }} — {{ taskTitle(task) }}</legend>
    <div class="batch-target">
      <div class="batch-directory">
        <label :for="`batch-arm-repo-${task.id}`" data-pl-part="field-label">{{ t('pipeline.batch_arm.repository') }}</label>
        <Select
          :id="`batch-arm-repo-${task.id}`" :model-value="draft.cwd" :options="cwdChoices"
          :disabled="disabled" block data-pl-part="input" :aria-label="t('pipeline.batch_arm.repository_for', { id: task.id })"
          @update:model-value="selectCwd"
        />
        <p v-if="repository && !projects.some(project => project.path === draft.cwd)" class="batch-note">
          {{ repository.name }}
        </p>
      </div>
      <label class="batch-directory">
        <span data-pl-part="field-label">{{ t('pipeline.batch_arm.directory') }}</span>
        <Input v-model="draft.cwd" data-pl-part="input" :aria-label="t('pipeline.batch_arm.directory_for', { id: task.id })" />
      </label>
    </div>
    <Checkbox
      v-model="draft.useWorktree" class="batch-check" data-pl-part="check"
      :label="t('sessions.launch_worktree_fields.toggle')"
    />
    <div class="batch-target">
      <template v-if="draft.useWorktree">
        <label>
          <span data-pl-part="field-label">{{ t('sessions.launch_worktree_fields.branch') }}</span>
          <Input v-model="draft.worktreeBranch" data-pl-part="input" data-testid="live-launch-worktree-branch" :aria-label="t('sessions.launch_worktree_fields.branch_aria')" />
        </label>
        <label>
          <span data-pl-part="field-label">{{ t('sessions.launch_worktree_fields.base') }}</span>
          <Input v-model="draft.worktreeBase" data-pl-part="input" data-testid="live-launch-worktree-base" :aria-label="t('sessions.launch_worktree_fields.base')" />
        </label>
      </template>
      <label>
        <span data-pl-part="field-label">{{ t('pipeline.batch_arm.skills') }}</span>
        <Input data-pl-part="input" :model-value="draft.skills.join(', ')" @change="draft.skills = $event.target.value.split(',').map(name => name.trim()).filter(Boolean)" />
      </label>
      <label>
        <span data-pl-part="field-label">{{ t('pipeline.batch_arm.skillArgs') }}</span>
        <Input v-model="draft.skillArgs" data-pl-part="input" />
      </label>
    </div>
    <p v-if="arm.error.value" role="alert" class="batch-warning" data-pl-part="batch-arm-warning">
      {{ arm.error.value }} <Button size="sm" data-pl-part="key" @click="arm.loadOptions">{{ t('pipeline.batch_arm.retry') }}</Button>
    </p>
    <p v-if="arm.skillsLoading.value" role="status" class="batch-note">{{ t('pipeline.batch_arm.validating') }}</p>
    <p v-if="arm.skillsError.value" role="alert" class="batch-warning" data-pl-part="batch-arm-warning">
      {{ arm.skillsError.value }} <Button size="sm" data-pl-part="key" @click="refreshSkills">{{ t('pipeline.batch_arm.retry_skills') }}</Button>
    </p>
    <p v-if="missing.length" role="alert" class="batch-warning" data-pl-part="batch-arm-warning">{{ t('pipeline.batch_arm.missing_skills', { names: missing.join(', ') }) }}</p>
    <p v-if="row.notice" role="status" class="batch-note">{{ row.notice }}</p>
    <p v-if="row.refusal" role="alert" tabindex="0" class="batch-warning" data-pl-part="batch-arm-warning">
      {{ row.refusal.message }}
      <span v-if="row.refusal.field">{{ t('pipeline.task_arm_sheet.rejected_field') }} <code>{{ row.refusal.field }}</code></span>
    </p>
    <p v-if="row.notice" role="status" class="batch-note">{{ row.notice }}</p>
    <details><summary>{{ t('pipeline.batch_arm.effective') }}</summary><pre>{{ JSON.stringify(armBody(draft, arm.providerRow(draft.provider)), null, 2) }}</pre></details>
    <AddProjectDialog v-if="addingProject" v-model:open="addingProject" @added="projectAdded" />
  </fieldset>
</template>

<style scoped>
.batch-row {
  display: grid;
  gap: .75rem;
  min-width: 0;
  margin: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-md);
  padding: .75rem;
  overflow-wrap: anywhere;
}
legend { max-width: 100%; padding-inline: .25rem; font-weight: 600; }
.batch-target { display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 12rem), 1fr)); gap: .75rem; }
.batch-target > * { display: grid; align-content: start; min-width: 0; gap: .25rem; }
.batch-check { justify-self: start; }
.batch-note { color: var(--color-fg-muted); }
.batch-warning { color: var(--color-danger-strong); }
summary { cursor: pointer; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>

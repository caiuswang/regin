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

watch(() => [draft.cwd, draft.provider], refreshSkills, { flush: 'sync' })

function refreshSkills() {
  return arm.loadSkills(draft.cwd, draft.provider)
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
  <fieldset :data-testid="`batch-arm-row-${task.id}`" class="batch-row">
    <legend>#{{ task.id }} — {{ taskTitle(task) }}</legend>
    <div class="batch-target">
      <div class="batch-directory">
        <label :for="`batch-arm-repo-${task.id}`">{{ t('pipeline.batch_arm.repository') }}</label>
        <Select
          :id="`batch-arm-repo-${task.id}`" :model-value="draft.cwd" :options="cwdChoices"
          :disabled="disabled" block :aria-label="t('pipeline.batch_arm.repository_for', { id: task.id })"
          @update:model-value="selectCwd"
        />
        <p v-if="repository && !projects.some(project => project.path === draft.cwd)" class="batch-note">
          {{ repository.name }}
        </p>
      </div>
      <label class="batch-directory">
        {{ t('pipeline.batch_arm.directory') }}
        <Input v-model="draft.cwd" :aria-label="t('pipeline.batch_arm.directory_for', { id: task.id })" />
      </label>
    </div>
    <label class="batch-check"><Checkbox v-model="draft.useWorktree" />{{ t('sessions.launch_worktree_fields.toggle') }}</label>
    <div class="batch-target">
      <template v-if="draft.useWorktree">
        <label>
          {{ t('sessions.launch_worktree_fields.branch') }}
          <Input v-model="draft.worktreeBranch" data-testid="live-launch-worktree-branch" />
        </label>
        <label>
          {{ t('sessions.launch_worktree_fields.base') }}
          <Input v-model="draft.worktreeBase" data-testid="live-launch-worktree-base" />
        </label>
      </template>
      <label>
        {{ t('pipeline.batch_arm.skills') }}
        <Input :model-value="draft.skills.join(', ')" @change="draft.skills = $event.target.value.split(',').map(name => name.trim()).filter(Boolean)" />
      </label>
      <label>
        {{ t('pipeline.batch_arm.skillArgs') }}
        <Input v-model="draft.skillArgs" />
      </label>
    </div>
    <p v-if="arm.error.value" role="alert" class="batch-warning">
      {{ arm.error.value }} <Button size="sm" @click="arm.loadOptions">{{ t('pipeline.batch_arm.retry') }}</Button>
    </p>
    <p v-if="arm.skillsLoading.value" role="status" class="batch-note">{{ t('pipeline.batch_arm.validating') }}</p>
    <p v-if="arm.skillsError.value" role="alert" class="batch-warning">
      {{ arm.skillsError.value }} <Button size="sm" @click="refreshSkills">{{ t('pipeline.batch_arm.retry_skills') }}</Button>
    </p>
    <p v-if="missing.length" role="alert" class="batch-warning">{{ t('pipeline.batch_arm.missing_skills', { names: missing.join(', ') }) }}</p>
    <p v-if="row.notice" role="status" class="batch-note">{{ row.notice }}</p>
    <p v-if="row.refusal" role="alert" tabindex="0" class="batch-warning">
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
.batch-check { display: flex; align-items: center; gap: .5rem; }
.batch-note { color: var(--color-fg-muted); }
.batch-warning { color: var(--color-danger-strong); }
summary { cursor: pointer; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>

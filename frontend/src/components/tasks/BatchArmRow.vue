<script setup>
import { useI18n } from 'vue-i18n'
const { t } = useI18n()
import Input from '../ui/Input.vue'
import Checkbox from '../ui/Checkbox.vue'
import Button from '../ui/Button.vue'
import { armBody } from '../../composables/useTaskArm.js'
defineProps({ row: { type: Object, required: true } })
</script>

<template>
  <fieldset :data-testid="`batch-arm-row-${row.task.id}`" class="batch-row">
    <legend>#{{ row.task.id }} — {{ row.task.title }}</legend>
    <label>{{ t('pipeline.batch_arm.directory') }} <Input v-model="row.draft.cwd" :aria-label="t('pipeline.batch_arm.directory_for', { id: row.task.id })" /></label>
    <label><Checkbox v-model="row.draft.useWorktree" />{{ t('sessions.launch_worktree_fields.toggle') }}</label>
    <template v-if="row.draft.useWorktree">
      <label>{{ t('sessions.launch_worktree_fields.branch') }}<Input v-model="row.draft.worktreeBranch" data-testid="live-launch-worktree-branch" :aria-label="t('sessions.launch_worktree_fields.branch_aria')" /></label>
      <label>{{ t('sessions.launch_worktree_fields.base') }}<Input v-model="row.draft.worktreeBase" data-testid="live-launch-worktree-base" :aria-label="t('sessions.launch_worktree_fields.base')" /></label>
    </template>
    <p v-if="row.arm.skillsLoading.value" role="status">{{ t('pipeline.batch_arm.validating') }}</p>
    <p v-if="row.arm.skillsError.value" role="alert">{{ row.arm.skillsError.value }} <Button @click="row.arm.loadSkills(row.draft.cwd, row.draft.provider)">{{ t('pipeline.batch_arm.retry_skills') }}</Button></p>
    <p v-if="row.draft.skills.some(row.arm.skillMissing)" role="alert">{{ t('pipeline.batch_arm.missing_skills', { names: row.draft.skills.filter(row.arm.skillMissing).join(', ') }) }}</p>
    <p v-if="row.notice" role="status">{{ row.notice }}</p>
    <p v-if="row.reason" role="alert">{{ row.reason }}</p>
    <details><summary>{{ t('pipeline.batch_arm.effective') }}</summary><pre>{{ JSON.stringify(armBody(row.draft, row.arm.providerRow(row.draft.provider)), null, 2) }}</pre></details>
  </fieldset>
</template>

<style scoped>
.batch-row { min-width: 0; border: 1px solid var(--color-border); border-radius: var(--radius-md); padding: .75rem; }
pre { white-space: pre-wrap; overflow-wrap: anywhere; }
</style>

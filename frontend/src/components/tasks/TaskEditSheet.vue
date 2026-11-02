<script setup>
// Re-open a saved idea: its wording, its tags, its filing, and its images.
//
// The text and the images settle on different clocks, and that is deliberate.
// Text is a draft until Save PATCHes it, so Cancel really cancels. An image is
// written the moment it is pasted, because the task row already exists to hang
// it off and a "saved" thumbnail that vanishes on Cancel is a worse lie than
// one that appears immediately — the strip shows what the task carries right
// now, which is also what its next run will deliver.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import AddProjectLink from '../projects/AddProjectLink.vue'
import TaskImageStrip from './TaskImageStrip.vue'
import RefTextarea from '../refs/RefTextarea.vue'
import { PRIORITIES } from '../../utils/taskMeta.js'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { useProjects } from '../../composables/useProjects.js'
import { useUsers } from '../../composables/useUsers.js'
import { useAttachments } from '../../composables/useAttachments.js'
import { caretTarget, withCaretInsert } from '../../utils/caret'
import { attachmentRefBlock } from '../../utils/attachmentRefs'
import { useTaskEdit } from '../../composables/useTaskEdit.js'

const props = defineProps({
  task: { type: Object, required: true },
})
const emit = defineEmits(['close', 'saved'])
const { t } = useI18n()

const { draft, saving, editError, save } = useTaskEdit(props.task)
const { items: projects, ensure: ensureProjects } = useProjects()
const { items: users, ensure: ensureUsers } = useUsers()

// A fix step is owned by its defect and only `fix_items.create_for` makes one,
// so the sheet neither turns a task into a fix nor a fix into anything else.
const isFix = props.task.kind === 'fix'
const KIND_OPTIONS = computed(() => (isFix ? ['fix'] : ['task', 'spec', 'build'])
  .map(k => ({ value: k, label: t(`pipeline.task_edit_sheet.kind_option.${k}`) })))
const currentFeature = props.task.feature_id == null ? null
  : { id: props.task.feature_id, title: props.task.feature_title || '' }
const {
  items: imageItems, busy: imageBusy, error: imageError,
  bind: bindImages, add: addImages, remove: removeImage,
} = useAttachments()

onMounted(() => {
  bindImages(props.task)
  ensureProjects()
  ensureUsers()
})

// Paste and drop are bound on the form rather than on the strip: an operator
// pastes into the field they are typing in, and the event bubbles to here.
const bodyArea = ref(null)

// Attaching is only half of it: the bytes are useless to a reader until the
// prose names them, and `![](image:N)` is unguessable. The task is saved, so
// the index here is the server's own from the moment the upload returns.

async function takeImages(source, event) {
  const refs = attachmentRefBlock(await addImages(source))
  if (!refs) return
  draft.value.body = withCaretInsert(
    caretTarget(event, bodyArea.value), draft.value.body, refs)
}

async function onPaste(e) {
  if (!attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  await takeImages(e.clipboardData, e)
}

async function onDrop(e) {
  if (!attachmentFilesFrom(e.dataTransfer).length) return
  e.preventDefault()
  await takeImages(e.dataTransfer, e)
}

async function submit() {
  if (await save()) emit('saved')
}
</script>

<template>
  <Dialog
    data-pl-part="dialog"
    :open="true"
    :title="t('pipeline.task_edit_sheet.title')"
    :description="t('pipeline.task_edit_sheet.description')"
    @update:open="v => !v && emit('close')"
  >
    <form
      class="task-edit-form"
      data-testid="task-edit-form"
      @submit.prevent="submit"
      @paste="onPaste"
      @dragover.prevent
      @drop="onDrop"
    >
      <div>
        <label class="field-label" data-pl-part="field-label" for="task-edit-title">{{ t('pipeline.task_composer_dialog.title_label') }}</label>
        <Input
          id="task-edit-title"
          data-pl-part="input"
          v-model="draft.title"
          type="text"
          :error="!!editError"
          :aria-label="t('pipeline.task_edit_sheet.title_aria')"
        />
      </div>
      <div>
        <label class="field-label" data-pl-part="field-label" for="task-edit-body">{{ t('pipeline.task_composer_dialog.details') }}</label>
        <RefTextarea
          id="task-edit-body"
          data-pl-part="input"
          ref="bodyArea"
          v-model="draft.body"
          :project="draft.project_id"
          :feature="draft.feature_id"
          :rows="4"
          :aria-label="t('pipeline.task_edit_sheet.body_aria')"
        />
      </div>
      <div>
        <label class="field-label" data-pl-part="field-label" for="task-edit-tags">
          {{ t('pipeline.task_composer_dialog.tags') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.comma_separated') }}</span>
        </label>
        <Input
          id="task-edit-tags"
          data-pl-part="input"
          v-model="draft.tags"
          type="text"
          :aria-label="t('pipeline.task_edit_sheet.tags_aria')"
        />
      </div>
      <div class="task-edit-row">
        <div class="task-edit-col">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.priority') }}</span>
          <Select
            data-pl-part="input"
            v-model="draft.priority"
            block
            :options="PRIORITIES.map(p => ({ value: p.value, label: t(`pipeline.task_composer_dialog.priority_option.${p.value}`) }))"
            :aria-label="t('pipeline.task_edit_sheet.priority_aria')"
            data-testid="task-edit-priority"
          />
        </div>
        <div class="task-edit-col">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.project') }}
            <AddProjectLink v-if="!projects.length" testid="task-edit-add-project" @added="a => { if (a.project) draft.project_id = String(a.project.id) }" />
          </span>
          <Select
            data-pl-part="input"
            v-model="draft.project_id"
            block
            :options="[{ value: '', label: t('pipeline.task_edit_sheet.no_project') },
                       ...projects.map(p => ({ value: String(p.id),
                                               label: p.name }))]"
            :aria-label="t('pipeline.task_edit_sheet.project_aria')"
            data-testid="task-edit-project"
          />
        </div>
      </div>
      <div class="task-edit-row">
        <div class="task-edit-col">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_edit_sheet.kind') }}</span>
          <Select
            data-pl-part="input"
            v-model="draft.kind"
            block
            :options="KIND_OPTIONS"
            :disabled="isFix"
            :aria-label="t('pipeline.task_edit_sheet.kind_aria')"
            data-testid="task-edit-kind"
          />
        </div>
        <div class="task-edit-col">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_edit_sheet.assignee') }}</span>
          <Select
            data-pl-part="input"
            v-model="draft.assignee"
            block
            :options="[{ value: '', label: t('pipeline.task_edit_sheet.unassigned') },
                       ...users.map(u => ({ value: String(u.id), label: u.name }))]"
            :aria-label="t('pipeline.task_edit_sheet.assignee_aria')"
            data-testid="task-edit-assignee"
          />
        </div>
      </div>
      <div>
        <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.feature') }}</span>
        <FeaturePicker
          v-model="draft.feature_id"
          :current="currentFeature"
          :label="t('pipeline.task_composer_dialog.feature_label')"
          :placeholder="t('pipeline.task_edit_sheet.feature_placeholder')"
          testid="task-edit-feature"
        />
      </div>
      <div>
        <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.images') }}</span>
        <TaskImageStrip
          :items="imageItems"
          :busy="imageBusy"
          :error="imageError"
          @pick="takeImages"
          @remove="removeImage"
        />
      </div>
    </form>

    <p v-if="editError" class="task-edit-error" role="alert" data-testid="task-edit-error">
      {{ editError }}
    </p>

    <template #footer>
      <Button variant="ghost" data-pl-part="key" @click="emit('close')">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        data-pl-part="key--primary"
        :disabled="saving || !draft.title.trim()"
        data-testid="task-edit-save"
        @click="submit"
      >
        {{ saving ? t('common.status.saving') : t('pipeline.task_edit_sheet.save_changes') }}
      </Button>
    </template>
  </Dialog>
</template>

<style scoped>
.task-edit-form {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
    min-width: 0;
}
.task-edit-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
}
.task-edit-col { flex: 1 1 10rem; min-width: 0; }
.task-edit-error {
    margin-top: 0.75rem;
    font-size: 0.8125rem;
    color: var(--color-danger);
}
</style>

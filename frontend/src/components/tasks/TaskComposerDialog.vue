<script setup>
// Capture, as a dialog rather than a card pinned above the list.
//
// The old composer stood permanently expanded at the top of /tasks and cost
// the first screenful of every visit, on a page whose job is reading a
// backlog. Behind a button and a `c` chord it costs nothing until it is
// wanted, and the list starts at the top of the page.
//
// Wider than QuickCaptureBubble on purpose: this is the curation surface, so
// it carries the fields — tags, priority, project — the bubble deliberately
// omits to stay a one-thought capture.
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import CreationKindSelector from '../pipeline/CreationKindSelector.vue'
import Input from '../ui/Input.vue'
import Select from '../ui/Select.vue'
import AddProjectLink from '../projects/AddProjectLink.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import PlSlot from '../pipeline/PlSlot.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import TaskImageStrip from './TaskImageStrip.vue'
import TaskAttachedBlocks from './TaskAttachedBlocks.vue'
import MarkdownEditor from '../editor/MarkdownEditor.vue'
import { PRIORITIES } from '../../utils/taskMeta.js'
import { TITLE_MAX, emptyDraft, useTaskMutations }
  from '../../composables/useTasks.js'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { useAttachments } from '../../composables/useAttachments.js'
import { carriedProject, projectOptions, useProjects }
  from '../../composables/useProjects.js'

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  composer: { type: Boolean, default: false },
  seed: { type: Object, default: null },
  projects: { type: Array, default: () => [] },
  // The Tasks toolbar's project — a repo id, `none`, or `''` for every one.
  project: { type: String, default: '' },
  // `{ id, title, project_id? }` of the feature the opening page names — a
  // chip, not a lock. A `project_id` key, even null, is the feature's own
  // project and outranks the toolbar's: a step is filed where its feature is.
  feature: { type: Object, default: null },
})
const emit = defineEmits(['created', 'switch-kind'])
const { t } = useI18n()

// A theme may draw these as keys, so each carries its bar glyph too.
const PRIORITY_CHOICES = computed(() => PRIORITIES.map(p => ({
  value: p.value,
  label: t(`pipeline.task_composer_dialog.priority_option.${p.value}`),
  glyph: `bars.${p.bars}`,
})))
// A free-form step may declare any stage but fix: a fix step belongs to a
// defect and is made from the defect, never typed here.
const STAGE_CHOICES = [
  { value: 'task', labelKey: 'pipeline.task_composer_dialog.stage_option.task' },
  { value: 'spec', labelKey: 'pipeline.stage.spec' },
  { value: 'build', labelKey: 'pipeline.task_composer_dialog.stage_option.build' },
]
const stageChoices = computed(() => STAGE_CHOICES.map(s => ({ value: s.value, label: t(s.labelKey) })))

const { formError, create } = useTaskMutations()
const { items: projectList, ensure: ensureProjects } = useProjects()
const saving = ref(false)
const draft = ref(emptyDraft())
const titleInput = ref(null)
// Bound to no task: a composer image has no row to hang off until the capture
// lands, so it is held in the browser and flushed against the new id.
const {
  items: images, busy: imagesBusy, error: imagesError,
  add: addImages, remove: removeImage, flush: flushImages, reset: resetImages,
} = useAttachments()

// The dialog outlives the page that prefilled it, so a prefill the operator
// left untouched is withdrawn when a page naming no feature opens it again.
let prefilled = ''
let placedProject = null
// The images cannot survive a close: they are browser blobs held against a
// task id that does not exist yet, and a thumbnail still sitting there on the
// next open would belong to an idea that was never captured.
function prefillFeature() {
  if (props.feature?.id) {
    draft.value.feature_id = prefilled = String(props.feature.id)
  } else if (prefilled && draft.value.feature_id === prefilled) {
    draft.value.feature_id = prefilled = ''
  }
}

async function prefillProject() {
  const before = draft.value.project_id
  const start = props.feature && 'project_id' in props.feature
    ? props.feature.project_id : props.project
  await ensureProjects()
  // A pick made while the list was loading is the operator's, not ours.
  if (draft.value.project_id === before) {
    draft.value.project_id = placedProject = carriedProject(start, projectList.value)
  }
}

let visited = false
watch(open, async (isOpen) => {
  if (!isOpen) {
    if (!props.composer) resetImages()
    return
  }
  if (props.composer && visited) return
  visited = true
  const was = draft.value.feature_id
  prefillFeature()
  const fresh = !draft.value.title && !draft.value.body
  // A project this dialog chose follows the feature it was chosen for; one the
  // operator picked stays theirs.
  const ours = placedProject !== null && draft.value.project_id === placedProject
  if (props.seed) {
    draft.value.title = props.seed.title || ''
    draft.value.body = props.seed.body || ''
  }
  await nextTick()
  titleInput.value?.focus()
  // A starting value: a half-typed idea reopened keeps the project the
  // operator already picked for it. Read off the list once it has loaded, as
  // NewFeatureDialog does — a dialog opened before the repos answered would
  // otherwise carry nothing, and its `@` would search every project.
  if (!fresh && !(draft.value.feature_id !== was && ours)) return
  await prefillProject()
}, { immediate: true })
// The stage is a step's place in ONE feature: moved to another, or cleared,
// it would name a step nobody chose for it.
watch(() => draft.value.feature_id, () => { draft.value.kind = 'task' })

const bodyArea = ref(null)

// Attaching is only half of it: the bytes are useless to a reader until the
// prose names them, and `![](image:N)` is unguessable. The index a held file
// carries is allocated in the browser and asked for at flush, so the reference
// is writable at the moment of the paste rather than after the row exists.
async function takeImages(source, event) {
  bodyArea.value?.insertImages(await addImages(source), event)
}

const attach = (source) => addImages(source)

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

// The images are uploaded BEFORE the caller reloads, so the new row renders
// already carrying them. A capture that saved but could not take one of its
// images still clears the draft — the task exists, and the strip's own error
// says which half failed.
async function submit() {
  // The editor's Mod-Enter reaches here without the disabled button between.
  if (saving.value) return
  saving.value = true
  try {
    const task = await create(draft.value)
    if (!task) return
    await flushImages(task.id)
    reset()
    open.value = false
    emit('created', task)
  } catch (e) {
    formError.value = e?.message || String(e)
  } finally {
    saving.value = false
  }
}

function reset() {
  draft.value = emptyDraft()
  resetImages()
}
</script>

<template>
  <Dialog
    :open="open"
    @update:open="value => { if (!saving) open = value }"
    :title="t('pipeline.task_composer_dialog.title')"
    :description="t('pipeline.task_composer_dialog.description')"
    :kicker="t('pipeline.task_composer_dialog.kicker')"
    :hint="t('pipeline.task_composer_dialog.hint')"
    wide
    data-pl-part="dialog"
    data-testid="task-composer"
  >
    <template #mark><PlGlyph kind="dialog.task" :scale="2" /></template>
    <CreationKindSelector v-if="composer" kind="task" :disabled="saving"
      @select="kind => $emit('switch-kind', { kind, title: draft.title, body: draft.body })" />
    <form class="space-y-3" @submit.prevent="submit" @paste="onPaste"
          @dragover.prevent @drop="onDrop">
      <div>
        <label class="field-label" for="task-title" data-pl-part="field-label"
               :data-pl-count="`${draft.title.length}/${TITLE_MAX}`">{{ t('pipeline.task_composer_dialog.title_label') }}</label>
        <Input
          id="task-title"
          ref="titleInput"
          v-model="draft.title"
          type="text"
          :error="!!formError"
          :placeholder="t('pipeline.task_composer_dialog.title_placeholder', { max: TITLE_MAX })"
          data-testid="task-title"
          data-pl-part="input"
          @keyup.enter="submit"
        />
      </div>
      <div>
        <label class="field-label" for="task-body" data-pl-part="field-label">
          {{ t('pipeline.task_composer_dialog.details') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.optional') }}</span>
        </label>
        <MarkdownEditor
          id="task-body" ref="bodyArea" v-model="draft.body" data-pl-part="input"
          :project="draft.project_id ? Number(draft.project_id) : null"
          :images="images" :attach="attach"
          :expandable="false" :outline="false" mode-scope="compose"
          preview-testid="task-body-compose-rich"
          class="tc-body"
          :aria-label="t('pipeline.task_composer_dialog.body_aria')"
          :rows="4"
          @submit="submit"
        />
        <TaskAttachedBlocks :draft="draft" :active="open" />
      </div>
      <div class="tc-row" data-pl-part="field-row">
        <div class="tc-col" data-pl-part="field" data-pl-field="tags">
          <label class="field-label" for="task-tags" data-pl-part="field-label">
            {{ t('pipeline.task_composer_dialog.tags') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.comma_separated') }}</span>
          </label>
          <Input id="task-tags" v-model="draft.tags" type="text" data-pl-part="input" />
        </div>
        <div class="tc-col" data-pl-part="field" data-pl-field="priority">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.priority') }}</span>
          <PlSlot
            v-model="draft.priority"
            name="ChoiceField"
            :options="PRIORITY_CHOICES"
            :aria-label="t('pipeline.task_composer_dialog.priority')"
            data-testid="task-composer-priority"
          />
        </div>
        <div class="tc-col" data-pl-part="field" data-pl-field="project">
          <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.project') }}
            <AddProjectLink v-if="!projects.length" testid="task-composer-add-project" @added="a => { if (a.project) draft.project_id = String(a.project.id) }" />
          </span>
          <Select
            data-pl-part="input"
            v-model="draft.project_id"
            block
            :options="projectOptions(projects)"
            :aria-label="t('pipeline.task_composer_dialog.project')"
            data-testid="task-composer-project"
          />
        </div>
      </div>
      <div>
        <span class="field-label" data-pl-part="field-label">
          {{ t('pipeline.task_composer_dialog.feature') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.optional') }}</span>
        </span>
        <FeaturePicker
          v-model="draft.feature_id" :current="feature"
          :label="t('pipeline.task_composer_dialog.feature_label')" testid="task-composer-feature"
        />
      </div>
      <div v-if="draft.feature_id" data-pl-part="field" data-pl-field="stage">
        <span class="field-label" data-pl-part="field-label">{{ t('pipeline.task_composer_dialog.stage') }}</span>
        <PlSlot
          v-model="draft.kind"
          name="ChoiceField"
          :options="stageChoices"
          :aria-label="t('pipeline.task_composer_dialog.stage')"
          data-testid="task-composer-stage"
        />
      </div>
      <div>
        <span class="field-label" data-pl-part="field-label">
          {{ t('pipeline.task_composer_dialog.images') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.optional') }}</span>
        </span>
        <TaskImageStrip
          data-pl-part="drop"
          :items="images"
          :busy="imagesBusy"
          :error="imagesError"
          @pick="takeImages"
          @remove="removeImage"
        />
      </div>
      <p v-if="formError" class="tc-error" role="alert" data-testid="task-form-error">
        {{ formError }}
      </p>
    </form>

    <template #footer>
      <Button variant="secondary" data-pl-part="key" :disabled="saving" @click="open = false">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        data-pl-part="key--primary"
        data-pl-mark="✦"
        :disabled="saving || !draft.title.trim()"
        data-testid="task-submit"
        @click="submit"
      >
        {{ t('pipeline.task_composer_dialog.capture') }}
      </Button>
    </template>
  </Dialog>
</template>

<style scoped>
.tc-row {
    display: flex;
    flex-wrap: wrap;
    gap: 0.75rem;
}
.tc-col { flex: 1 1 10rem; min-width: 0; }
.tc-body { margin-top: 0; }
.tc-error {
    font-size: 0.8125rem;
    color: var(--color-danger);
}
</style>

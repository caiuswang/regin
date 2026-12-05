<script setup>
// Declaring a feature from the population page — and adopting one that already
// exists in a tracker.
//
// The spec field is offered here and not deferred to the ledger page because
// the thing worth writing down is what the feature is for, and it is never
// closer to hand than at the moment somebody decides to have one. It stays
// optional: a feature with a title and no spec is a real row, and refusing it
// would push the operator back to the command line the page exists to replace.
//
// Adopting is a MODE, not a second field. The two shapes have two writers of
// the title — a native feature's is typed here, an adopted one's comes from the
// fetch — so one input meaning either a title to write or a reference to
// resolve is exactly the ambiguity the modes remove. `POST /api/features` has
// carried `ref` since the endpoint existed; until now nothing in the browser
// could reach it, so an issue could only be adopted from the CLI.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import CreationKindSelector from '../pipeline/CreationKindSelector.vue'
import Input from '../ui/Input.vue'
import MarkdownEditor from '../editor/MarkdownEditor.vue'
import Select from '../ui/Select.vue'
import AddProjectLink from '../projects/AddProjectLink.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import TaskImageStrip from '../tasks/TaskImageStrip.vue'
import { useAttachments } from '../../composables/useAttachments.js'
import { carriedProject, projectOptions, useProjects }
  from '../../composables/useProjects.js'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'

const open = defineModel('open', { type: Boolean, default: false })
// The Pipeline shell's `?project=` — a repo id, `none` or `all`. Only a repo
// id pre-selects; the other two mean nothing is known, so nothing is guessed.
const props = defineProps({
  composer: { type: Boolean, default: false },
  seed: { type: Object, default: null },
  scope: { type: String, default: '' },
  // `{ id, title }` of the feature this one is the next phase of, when the
  // dialog was opened as a follow-up. Linked in the create's own transaction.
  follows: { type: Object, default: null },
})
const emit = defineEmits(['declared', 'switch-kind'])
const { t } = useI18n()
const { items: projects, ensure: ensureProjects } = useProjects()

const mode = ref('declare')
const title = ref('')
const body = ref('')
const reference = ref('')
const provider = ref('')
const projectId = ref('')
const saving = ref(false)
const failed = ref('')
// `follows` is the `{ id, title }` the picker shows as its chip; `followsId` is
// what the picker holds and the only one of the two that is sent.
const follows = ref(null)
const followsId = ref('')
// A target the ask placed is the ask's, not the operator's: it is dropped by
// the next ask that names none. One the operator picked is part of the draft.
const followsPicked = ref(false)
watch(followsId, (id) => { if (!id) follows.value = null })

function pickFollows(row) {
  follows.value = row
  followsPicked.value = true
}
// Bound to no feature: the mockup is pasted before the row exists, so it is
// held in the browser and flushed against the new id. Nothing is staged
// server-side for a feature abandoned mid-typing, so there is no orphan.
const {
  items: images, busy: imagesBusy, error: imagesError,
  add: addImages, remove: removeImage, flush: flushImages, reset: resetImages,
} = useAttachments('features')

const adopting = computed(() => mode.value === 'adopt')
const description = computed(() => (adopting.value
  ? t('misc.new_feature_dialog.description_adopt')
  : t('misc.new_feature_dialog.description_declare')))

// The typed draft outlives a close — an Escape is not a decision to throw the
// words away — and ends only when the feature is declared or the operator
// discards it, as the task composer's does. The images cannot survive a close:
// they are browser blobs held against a feature id that does not exist yet.
const pristine = computed(() => !title.value && !body.value && !reference.value && !provider.value)

function discard() {
  mode.value = 'declare'
  title.value = ''
  body.value = ''
  reference.value = ''
  provider.value = ''
  failed.value = ''
  projectId.value = ''
  followsId.value = ''
  followsPicked.value = false
  resetImages()
}

let visited = false
watch(open, async (isOpen) => {
  if (!isOpen) {
    if (!props.composer) resetImages()
    return
  }
  if (props.composer && visited) return
  visited = true
  failed.value = ''
  if (props.follows) {
    follows.value = props.follows
    followsId.value = String(props.follows.id)
    followsPicked.value = false
    mode.value = 'declare'
  } else if (!followsPicked.value) {
    followsId.value = ''
  }
  if (!pristine.value) return
  if (props.seed) {
    title.value = props.seed.title || ''
    body.value = props.seed.body || ''
  }
  await ensureProjects()
  projectId.value = carriedProject(follows.value?.project_id, projects.value)
    || carriedProject(props.scope, projects.value)
}, { immediate: true })

const bodyArea = ref(null)

// Attaching is only half of it: a mockup the spec cannot name is a picture
// beside the spec rather than a picture in it, and `![](image:N)` is
// unguessable. The index a held file carries is allocated in the browser and
// asked for at flush, so the reference is writable before the feature exists.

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

// The empty title and the unresolvable reference are both refused by the
// server, and that refusal is the one this renders: a second rule in the page
// would be a second writer of what a feature needs, and the two drift.
async function declare() {
  // The editor's Mod-Enter reaches here without the disabled button between.
  if (saving.value) return
  saving.value = true
  failed.value = ''
  try {
    const payload = adopting.value
      ? { ref: reference.value.trim(), provider: provider.value.trim() }
      : { title: title.value, body: body.value,
          ...(followsId.value ? { follows: Number(followsId.value) } : {}) }
    payload.project_id = projectId.value ? Number(projectId.value) : null
    const ledger = await api.post('/features', payload)
    if (ledger?.ok === false) {
      failed.value = ledger.msg || t('misc.new_feature_dialog.refused')
      return
    }
    // Uploaded before the caller reloads, so the new row renders already
    // carrying them. A declare that saved but could not take an image still
    // closes — the feature exists, and the strip's own error says which half
    // failed.
    await flushImages(ledger.id)
    discard()
    open.value = false
    emit('declared', ledger)
  } catch (e) {
    failed.value = e?.message || String(e)
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    :open="open"
    @update:open="value => { if (!saving) open = value }"
    :title="adopting ? t('misc.new_feature_dialog.adopt_issue') : t('misc.new_feature_dialog.title_declare')"
    :description="description"
    :kicker="t('misc.new_feature_dialog.kicker')"
    data-pl-part="dialog"
    data-testid="new-feature"
  >
    <template #mark><PlGlyph kind="dialog.feature" :scale="2" /></template>
    <CreationKindSelector v-if="composer" kind="feature" :disabled="saving"
      @select="kind => $emit('switch-kind', { kind, title: title, body: body })" />
    <div class="nf-modes" role="group" :aria-label="t('misc.new_feature_dialog.modes_aria')">
      <Button
        :variant="adopting ? 'ghost' : 'secondary'"
        size="sm"
        data-pl-part="key"
        data-testid="mode-declare"
        :aria-pressed="!adopting"
        @click="mode = 'declare'"
      >{{ t('misc.new_feature_dialog.declare_new') }}</Button>
      <Button
        :variant="adopting ? 'secondary' : 'ghost'"
        size="sm"
        data-pl-part="key"
        data-testid="mode-adopt"
        :aria-pressed="adopting"
        @click="mode = 'adopt'"
      >{{ t('misc.new_feature_dialog.adopt_issue') }}</Button>
    </div>

    <form class="nf-form" @submit.prevent="declare" @paste="onPaste"
          @dragover.prevent @drop="onDrop">
      <template v-if="adopting">
        <label class="nf-label" for="nf-ref" data-pl-part="field-label">{{ t('misc.new_feature_dialog.issue_ref') }}</label>
        <Input
          id="nf-ref"
          v-model="reference"
          data-testid="adopt-ref"
          data-pl-part="input"
          :placeholder="t('misc.new_feature_dialog.issue_ref_placeholder')"
        />

        <label class="nf-label" for="nf-provider" data-pl-part="field-label">{{ t('misc.new_feature_dialog.provider') }}</label>
        <Input
          id="nf-provider"
          v-model="provider"
          data-testid="adopt-provider"
          data-pl-part="input"
          :placeholder="t('misc.new_feature_dialog.provider_placeholder')"
        />
      </template>

      <template v-else>
        <span class="nf-label" data-pl-part="field-label">{{ t('misc.new_feature_dialog.follows_label') }} <span class="nf-optional">{{ t('misc.new_feature_dialog.optional') }}</span></span>
        <div data-testid="declare-follows">
          <FeaturePicker
            v-model="followsId"
            :current="follows"
            :size="8"
            :label="t('misc.new_feature_dialog.follows_label')"
            testid="declare-follows-picker"
            @picked="pickFollows"
          />
        </div>
        <label class="nf-label" for="nf-title" data-pl-part="field-label">{{ t('misc.new_feature_dialog.title') }}</label>
        <Input
          id="nf-title"
          v-model="title"
          data-testid="declare-title"
          data-pl-part="input"
          :placeholder="t('misc.new_feature_dialog.title_placeholder')"
        />

        <label class="nf-label" for="nf-body" data-pl-part="field-label">{{ t('misc.new_feature_dialog.spec') }}</label>
        <MarkdownEditor
          id="nf-body"
          ref="bodyArea"
          v-model="body"
          :project="projectId ? Number(projectId) : null"
          :images="images" :attach="attach"
          :expandable="false" :outline="false" mode-scope="compose"
          preview-testid="declare-body-rich"
          class="nf-body"
          data-testid="declare-body"
          data-pl-part="input"
          :aria-label="t('misc.new_feature_dialog.spec_aria')"
          :rows="8"
          :placeholder="t('misc.new_feature_dialog.spec_placeholder')"
          @submit="declare"
          @attach-error="failed = $event"
        />
      </template>

      <span class="nf-label" data-pl-part="field-label">{{ t('misc.new_feature_dialog.project') }}
        <AddProjectLink v-if="!projects.length" testid="declare-add-project" @added="a => { if (a.project) projectId = String(a.project.id) }" />
      </span>
      <Select
        v-model="projectId"
        block
        :options="projectOptions(projects)"
        :aria-label="t('misc.new_feature_dialog.project')"
        data-pl-part="input"
        data-testid="declare-project"
      />

      <span class="nf-label" data-pl-part="field-label">{{ t('misc.new_feature_dialog.images') }} <span class="nf-optional">{{ t('misc.new_feature_dialog.optional') }}</span></span>
      <TaskImageStrip
        data-pl-part="drop"
        :items="images"
        :busy="imagesBusy"
        :error="imagesError"
        @pick="takeImages"
        @remove="removeImage"
      />

      <p v-if="failed" class="nf-fail" role="alert">{{ failed }}</p>
    </form>

    <template #footer>
      <Button
        v-if="!pristine"
        variant="ghost"
        data-pl-part="key"
        data-testid="declare-discard"
        :disabled="saving" @click="discard(); open = false"
      >{{ t('misc.new_feature_dialog.discard') }}</Button>
      <Button variant="ghost" data-pl-part="key" :disabled="saving" @click="open = false">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        data-pl-part="key--primary"
        data-pl-mark="⚑"
        data-testid="declare-submit"
        :disabled="saving"
        @click="declare"
      >{{ adopting ? t('misc.new_feature_dialog.adopt') : t('misc.new_feature_dialog.declare') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.nf-modes { display: flex; gap: 0.35rem; margin-bottom: 0.4rem; }
.nf-form { display: flex; flex-direction: column; gap: 0.35rem; }
.nf-label {
    font-size: 11.5px; font-weight: 600; color: var(--color-fg-subtle);
    margin-top: 0.4rem;
}
.nf-body { margin-top: 0; }
.nf-optional { font-weight: 400; color: var(--color-fg-faint); }
.nf-fail {
    margin-top: 0.5rem; font-size: 12px; color: var(--color-red-700);
}
</style>

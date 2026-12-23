<script setup>
// Report a defect from the Pipeline's "New ▾" menu.
//
// The feature is optional on purpose: a report blamed on nothing is what the
// triage queue exists for, and a picker that nudged the operator toward a
// guess would file a wrong parent — which inflates one feature's rounds and
// exonerates another. Nothing is preselected unless the page it was opened
// from already names the feature (a defect's own page).
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import CreationKindSelector from '../pipeline/CreationKindSelector.vue'
import Textarea from '../ui/Textarea.vue'
import MarkdownEditor from '../editor/MarkdownEditor.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import PlGlyph from '../pipeline/PlGlyph.vue'
import TaskImageStrip from '../tasks/TaskImageStrip.vue'
import { useAttachments } from '../../composables/useAttachments.js'
import { attachmentRefBlock } from '../../utils/attachmentRefs'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  composer: { type: Boolean, default: false },
  seed: { type: Object, default: null },
  // `{ id, title }` — shown as the picker's chip, so it reads as a choice.
  feature: { type: Object, default: null },
})
const emit = defineEmits(['created', 'switch-kind'])
const { t } = useI18n()

const symptom = ref('')
const editor = ref(null)
const saved = ref(null)
const uploadFailed = ref(false)
let submittedSymptom = ''
let caret = null
const locked = computed(() => saving.value || !!saved.value)
const featureId = ref('')
const paths = ref('')
const saving = ref(false)
const failed = ref('')
const {
  items: images, busy: imagesBusy, error: imagesError,
  add: addImages, remove: removeImage, flush: flushImages, reset: resetImages,
} = useAttachments('defects')

// A defect has no project of its own; it is its feature's. Named only while
// the chosen feature is the one the page handed over, whose project is known.
const featureProject = computed(() => (props.feature && 'project_name' in props.feature
  && featureId.value === String(props.feature.id)
  ? props.feature.project_name || t('misc.new_defect_dialog.no_project') : null))

const suspectPaths = computed(() => paths.value.split('\n').map(p => p.trim()).filter(Boolean))

function reset() {
  saved.value = null
  uploadFailed.value = false
  submittedSymptom = ''
  caret = null
  symptom.value = ''
  featureId.value = ''
  paths.value = ''
  failed.value = ''
  resetImages()
}

// The dialog outlives the page that prefilled it, so a prefill the operator
// left untouched is withdrawn when a page naming no feature opens it again.
let prefilled = ''
let visited = false
watch(open, (isOpen) => {
  if (!isOpen) {
    if (!props.composer) reset()
    return
  }
  if (props.composer && visited) return
  visited = true
  if (props.seed) symptom.value = props.seed.title || ''
  if (props.feature?.id) {
    featureId.value = prefilled = String(props.feature.id)
  } else if (prefilled && featureId.value === prefilled) {
    featureId.value = prefilled = ''
  }
}, { immediate: true })

function rememberCaret(event) {
  caret = event.target
}

async function takeImages(source) {
  if (locked.value) return []
  return (await addImages(source)).filter(item => item.kind === 'image')
}

async function insertImages(source, event) {
  const taken = await takeImages(source)
  if (!taken.length) return
  const field = editor.value
  const box = field?.textarea
  const target = event?.target ?? caret
  if (box && target === box) {
    const at = box.selectionEnd
    const end = at + attachmentRefBlock(taken).length
    box.setSelectionRange(at, at)
    field.insertImages(taken, { target: box })
    await nextTick()
    box.setSelectionRange(end, end)
  } else if (field?.editor?.view.dom.contains(target)) {
    field.insertImages(taken, event)
  } else {
    symptom.value += attachmentRefBlock(taken)
  }
}

function onPaste(event) {
  if (!attachmentFilesFrom(event.clipboardData).length) return
  event.preventDefault()
  return insertImages(event.clipboardData, event)
}

function removeCitation(text, idx) {
  const citation = `!\\[[^\\]]*\\]\\(image:${idx}\\)`
  return text.replace(new RegExp(`(?:\\n${citation}\\n|${citation})`, 'g'), '')
}

function discardImage(item) {
  if (locked.value) return
  removeImage(item)
  if (item.kind === 'image') symptom.value = removeCitation(symptom.value, item.idx)
}

function switchKind(kind) {
  const title = images.value.filter(item => item.kind === 'image')
    .reduce((text, item) => removeCitation(text, item.idx), symptom.value)
  emit('switch-kind', { kind, title })
}

const draftImages = computed(() => images.value.map(item =>
  item.draftIdx === undefined ? item : { ...item, idx: item.draftIdx }))
const pending = computed(() => images.value.filter(item => item.pending))
const partialMessage = computed(() => t('misc.new_defect_dialog.partial', {
  id: saved.value.defect.id, reason: imagesError.value,
  files: pending.value.map(item => item.name).join(', '),
}))

function complete() {
  const result = saved.value
  reset()
  open.value = false
  emit('created', result)
}

function referenceIndices(attachments) {
  const occupied = new Set(attachments.map(item => item.idx))
  let unused = Math.max(0, ...occupied, ...images.value.flatMap(item => [item.idx, item.draftIdx ?? 0]))
  const indices = new Map()
  for (const item of images.value) {
    const draft = item.draftIdx ?? item.idx
    if (!item.pending) indices.set(draft, item.idx)
    else if (occupied.has(draft)) indices.set(draft, ++unused)
  }
  return indices
}

async function saveReferences(abandon) {
  const result = saved.value
  if (result.outcome !== 'opened') return
  const changed = images.value.some(item => item.draftIdx !== undefined && item.draftIdx !== item.idx)
  if (!changed && !pending.value.length) return
  const path = `/defects/${result.defect.id}`
  const { defect } = await api.get(path)
  const indices = referenceIndices(defect.attachments ?? [])
  const citations = new Set()
  const updated = submittedSymptom.replace(/(!\[[^\]]*\]\(image:)(\d+)(\))/g, (ref, start, idx, end) => {
    const draft = Number(idx)
    if (!draftImages.value.some(item => item.idx === draft && item.url)) return ref
    const actual = indices.get(draft) ?? draft
    citations.add(actual)
    return start + actual + end
  })
  if (updated === result.defect.symptom && !abandon) return
  const response = await api.patch(path, {
    symptom: updated, draft_image_indices: [...citations], expected_symptom: result.defect.symptom,
  })
  if (response.ok === false) throw new Error(response.msg)
  saved.value = { ...result, defect: response.defect }
}

async function createDefect() {
  const payload = { symptom: symptom.value, suspect_paths: suspectPaths.value }
  if (featureId.value) payload.feature_id = Number(featureId.value)
  const indices = images.value.filter(item => item.kind === 'image').map(item => item.idx)
  if (indices.length) payload.draft_image_indices = indices
  const result = await api.post('/defects', payload)
  if (result?.ok === false) throw new Error(result.msg || t('misc.new_defect_dialog.refused'))
  submittedSymptom = result.defect.symptom
  saved.value = result
}

async function submit(abandon = false) {
  if (saving.value) return
  saving.value = true
  failed.value = ''
  try {
    if (!saved.value) await createDefect()
    uploadFailed.value = !abandon && !await flushImages(saved.value.defect.id)
    await saveReferences(abandon)
    if (!uploadFailed.value) complete()
  } catch (e) {
    const reason = e?.message || String(e)
    failed.value = saved.value
      ? t('misc.new_defect_dialog.reference_failed', { id: saved.value.defect.id, reason })
      : reason
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Dialog
    :open="open"
    @update:open="value => { if (!locked) open = value }"
    :title="t('misc.new_defect_dialog.title')"
    :description="t('misc.new_defect_dialog.description')"
    :kicker="t('misc.new_defect_dialog.kicker')"
    data-pl-part="dialog"
  >
    <template #mark><PlGlyph kind="defect.wild" :scale="2" /></template>
    <CreationKindSelector v-if="composer" kind="defect" :disabled="locked"
      @select="switchKind" />
    <form class="nd-form" data-testid="new-defect" @submit.prevent="submit()" @paste="onPaste">
      <fieldset class="nd-fields" :inert="locked">
        <label class="nd-label" for="nd-symptom" data-pl-part="field-label">{{ t('misc.new_defect_dialog.symptom') }}</label>
        <MarkdownEditor
          id="nd-symptom"
          ref="editor"
          v-model="symptom"
          :images="draftImages" :attach="takeImages" attachment-lines
          @focusin="rememberCaret" @attach-error="failed = $event"
          :feature="featureId ? Number(featureId) : null"
          :expandable="false" :outline="false" mode-scope="compose"
          preview-testid="new-defect-symptom"
          class="nd-symptom"
          data-testid="new-defect-symptom"
          data-pl-part="input"
          :aria-label="t('misc.new_defect_dialog.symptom_aria')"
          :rows="4"
          :placeholder="t('misc.new_defect_dialog.symptom_placeholder')"
          @submit="submit()"
        />

        <span class="nd-label" data-pl-part="field-label">{{ t('misc.new_defect_dialog.feature') }} <span class="nd-optional">{{ t('misc.new_defect_dialog.feature_optional') }}</span></span>
        <FeaturePicker v-model="featureId" :current="feature" :label="t('misc.defect_actions.feature_label')" testid="new-defect-feature" />
        <p v-if="featureProject" class="nd-project" data-testid="new-defect-project">
          {{ t('misc.new_defect_dialog.project', { name: featureProject }) }} <span class="nd-optional">{{ t('misc.new_defect_dialog.project_note') }}</span>
        </p>

        <label class="nd-label" for="nd-paths" data-pl-part="field-label">{{ t('misc.new_defect_dialog.paths') }} <span class="nd-optional">{{ t('misc.new_defect_dialog.paths_note') }}</span></label>
        <Textarea
          id="nd-paths"
          v-model="paths"
          :rows="2"
          data-testid="new-defect-paths"
          data-pl-part="input"
          :placeholder="t('misc.new_defect_dialog.paths_placeholder')"
        />

        <span class="nd-label" data-pl-part="field-label">{{ t('misc.new_defect_dialog.images') }} <span class="nd-optional">{{ t('misc.new_defect_dialog.optional') }}</span></span>
        <TaskImageStrip
          data-pl-part="drop"
          :items="images"
          :busy="imagesBusy"
          :error="saved ? '' : imagesError"
          @pick="insertImages"
          @remove="discardImage"
        />
      </fieldset>
      <p v-if="uploadFailed" class="nd-fail" role="alert" data-testid="new-defect-upload-error">{{ partialMessage }}</p>
      <p v-if="failed" class="nd-fail" role="alert" data-testid="new-defect-error">{{ failed }}</p>
    </form>

    <template #footer>
      <Button v-if="uploadFailed" variant="ghost" data-pl-part="key" :disabled="saving" @click="submit(true)">
        {{ t('misc.new_defect_dialog.abandon') }}
      </Button>
      <Button v-else-if="saved && failed" variant="ghost" data-pl-part="key" :disabled="saving" @click="complete">
        {{ t('common.actions.close') }}
      </Button>
      <Button v-else-if="!saved" variant="ghost" data-pl-part="key" :disabled="saving" @click="open = false">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        data-pl-part="key--primary"
        data-testid="new-defect-submit"
        :disabled="saving"
        @click="submit()"
      >{{ t(saved ? 'misc.new_defect_dialog.retry' : 'misc.new_defect_dialog.report') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.nd-fields { display: flex; flex-direction: column; gap: 0.35rem; border: 0; padding: 0; margin: 0; min-inline-size: 0; }
.nd-form { display: flex; flex-direction: column; gap: 0.35rem; }
.nd-label { font-size: 11.5px; font-weight: 600; color: var(--color-fg-subtle); margin-top: 0.4rem; }
.nd-symptom { margin-top: 0; }
.nd-optional { font-weight: 400; color: var(--color-fg-faint); }
.nd-project { margin: 0; font-size: 11.5px; color: var(--color-fg-muted); }
.nd-fail { margin-top: 0.5rem; font-size: 12px; color: var(--color-danger); }
</style>

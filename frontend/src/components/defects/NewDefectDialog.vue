<script setup>
// Report a defect from the Pipeline's "New ▾" menu.
//
// The feature is optional on purpose: a report blamed on nothing is what the
// triage queue exists for, and a picker that nudged the operator toward a
// guess would file a wrong parent — which inflates one feature's rounds and
// exonerates another. Nothing is preselected unless the page it was opened
// from already names the feature (a defect's own page).
import { computed, ref, watch } from 'vue'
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
    if (!props.composer) resetImages()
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

async function onPaste(e) {
  if (!attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  await addImages(e.clipboardData)
}

// The empty symptom is the server's to refuse (`symptom is required`), and
// that sentence is the one rendered — a second rule here would drift from it.
async function submit() {
  if (saving.value) return
  saving.value = true
  failed.value = ''
  try {
    const payload = { symptom: symptom.value, suspect_paths: suspectPaths.value }
    if (featureId.value) payload.feature_id = Number(featureId.value)
    const result = await api.post('/defects', payload)
    if (result?.ok === false) {
      failed.value = result.msg || t('misc.new_defect_dialog.refused')
      return
    }
    await flushImages(result.defect.id)
    reset()
    open.value = false
    emit('created', result)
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
    :title="t('misc.new_defect_dialog.title')"
    :description="t('misc.new_defect_dialog.description')"
    :kicker="t('misc.new_defect_dialog.kicker')"
    data-pl-part="dialog"
  >
    <template #mark><PlGlyph kind="defect.wild" :scale="2" /></template>
    <CreationKindSelector v-if="composer" kind="defect" :disabled="saving"
      @select="kind => $emit('switch-kind', { kind, title: symptom })" />
    <form class="nd-form" data-testid="new-defect" @submit.prevent="submit" @paste="onPaste">
      <label class="nd-label" for="nd-symptom" data-pl-part="field-label">{{ t('misc.new_defect_dialog.symptom') }}</label>
      <MarkdownEditor
        id="nd-symptom"
        v-model="symptom"
        :feature="featureId ? Number(featureId) : null"
        :expandable="false" :outline="false" mode-scope="compose"
        preview-testid="new-defect-symptom"
        class="nd-symptom"
        data-testid="new-defect-symptom"
        data-pl-part="input"
        :aria-label="t('misc.new_defect_dialog.symptom_aria')"
        :rows="4"
        :placeholder="t('misc.new_defect_dialog.symptom_placeholder')"
        @submit="submit"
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
        :error="imagesError"
        @pick="addImages"
        @remove="removeImage"
      />

      <p v-if="failed" class="nd-fail" role="alert" data-testid="new-defect-error">{{ failed }}</p>
    </form>

    <template #footer>
      <Button variant="ghost" data-pl-part="key" :disabled="saving" @click="open = false">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        data-pl-part="key--primary"
        data-testid="new-defect-submit"
        :disabled="saving"
        @click="submit"
      >{{ t('misc.new_defect_dialog.report') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.nd-form { display: flex; flex-direction: column; gap: 0.35rem; }
.nd-label { font-size: 11.5px; font-weight: 600; color: var(--color-fg-subtle); margin-top: 0.4rem; }
.nd-symptom { margin-top: 0; }
.nd-optional { font-weight: 400; color: var(--color-fg-faint); }
.nd-project { margin: 0; font-size: 11.5px; color: var(--color-fg-muted); }
.nd-fail { margin-top: 0.5rem; font-size: 12px; color: var(--color-danger); }
</style>

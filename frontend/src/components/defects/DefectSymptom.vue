<script setup>
// The symptom, edited where it is read: a click turns it into the field, so
// correcting the wording is not a menu verb with a form of its own.
//
// Edited as source only (`verbatim`): a symptom is quoted input, shown as
// typed (defect-symptom-verbatim), so a rich face would edit a rendering Save
// never produces. The one exception is `![](image:N)`: a pasted screenshot is
// written into the wording as that reference at the caret and drawn in place
// once the row is open, because "this, here" is what a reporter means by it.
//
// The paste uploads at once, so the edit owns what it pasted: Cancel or
// leaving mid-edit detaches it, and Save detaches whatever the saved wording
// no longer cites. Evidence the defect already carried is never touched.
import { computed, nextTick, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { refusalOf, runRemedy } from '../../composables/useDefectRemedy'
import { useConfirm } from '../../composables/useConfirm'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { attachmentRefsIn } from '../../utils/attachmentRefs'
import Button from '../ui/Button.vue'
import MarkdownEditor from '../editor/MarkdownEditor.vue'
import DefectRefusal from './DefectRefusal.vue'
import DefectSymptomText from './DefectSymptomText.vue'

const props = defineProps({
  defect: { type: Object, required: true },
  canWrite: { type: Boolean, default: false },
  clamped: { type: Boolean, default: false },
  // The row's `useAttachments('defects')`, shared with its evidence strip.
  images: { type: Object, required: true },
})
const emit = defineEmits(['changed'])

const { confirm } = useConfirm()
const { t } = useI18n()
const editing = ref(false)
const value = ref('')
const busy = ref(false)
const refusal = ref(null)
const field = ref(null)

const editable = computed(() => props.canWrite && !props.clamped)
const blank = computed(() => !value.value.trim())

const shown = computed(() => (props.clamped ? null : props.images.items.value))
const attachedIdx = computed(() => (props.defect.attachments || []).map(img => img.idx))

let pasted = new Set()

async function detach(idxs) {
  let removed = 0
  for (const idx of idxs) {
    const item = props.images.items.value.find(i => i.idx === idx)
    if (item && await props.images.remove(item)) removed += 1
  }
  return removed
}

onUnmounted(() => {
  if (!editing.value) return
  for (const idx of pasted) api.del(`/defects/${props.defect.id}/attachments/${idx}`)
})

async function start(e) {
  // A reference inside the wording is a link, not a request to edit.
  if (!editable.value || e?.target?.closest?.('a')) return
  value.value = props.defect.symptom
  pasted = new Set()
  refusal.value = null
  editing.value = true
  await nextTick()
  field.value?.textarea?.focus()
}

async function cancel() {
  editing.value = false
  refusal.value = null
  const dropped = pasted
  pasted = new Set()
  if (await detach(dropped)) emit('changed', t('misc.defect_symptom.unsaved_removed', { id: props.defect.id }))
}

async function save() {
  if (blank.value || busy.value) return
  const symptom = value.value.trim()
  if (symptom === props.defect.symptom) return cancel()
  busy.value = true
  refusal.value = null
  try {
    const body = await api.patch(`/defects/${props.defect.id}`, { symptom })
    if (body?.ok === false) {
      refusal.value = refusalOf(body)
      return
    }
    editing.value = false
    const kept = attachmentRefsIn(symptom)
    const orphaned = [...pasted].filter(idx => !kept.has(idx))
    pasted = new Set()
    await detach(orphaned)
    emit('changed', t('misc.defect_symptom.edited', { id: props.defect.id }))
  } catch (e) {
    refusal.value = refusalOf(e?.message || String(e))
  } finally {
    busy.value = false
  }
}

// A screenshot pasted while correcting the wording is evidence for this
// defect, written at once and cited at the caret; a text paste is left to
// the field.
async function onPaste(e) {
  if (!attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  busy.value = true
  let taken
  try {
    taken = await props.images.add(e.clipboardData)
  } finally {
    busy.value = false
  }
  for (const item of taken) pasted.add(item.idx)
  field.value?.insertImages(taken, e)
  if (props.images.error.value) refusal.value = refusalOf(props.images.error.value)
  if (taken.length) {
    emit('changed', t('misc.defect_actions.done.images_attached', { id: props.defect.id, n: taken.length }, taken.length))
  }
}

async function onRemedy(remedy) {
  busy.value = true
  const result = await runRemedy(remedy, { confirm }).finally(() => { busy.value = false })
  if (!result.ok) {
    if (result.refusal) refusal.value = result.refusal
    return
  }
  editing.value = false
  refusal.value = null
  emit('changed', result.message, result.keeper ? { keeper: result.keeper } : undefined)
}
</script>

<template>
  <form v-if="editing" class="ds-edit" @submit.prevent="save">
    <label class="sr-only" :for="`ds-${defect.id}`">{{ t('misc.defect_symptom.field_label', { id: defect.id }) }}</label>
    <MarkdownEditor
      :id="`ds-${defect.id}`"
      ref="field"
      v-model="value"
      verbatim
      class="ds-field"
      rows="3"
      :feature="defect.feature_id"
      :disabled="busy"
      :error="blank"
      :data-testid="`defect-edit-field-${defect.id}`"
      @keydown.esc.stop.prevent="cancel"
      @keydown.meta.enter.prevent="save"
      @keydown.ctrl.enter.prevent="save"
      @paste="onPaste"
    />
    <div class="ds-actions">
      <Button type="submit" size="sm" :disabled="busy || blank"
              :data-testid="`defect-edit-submit-${defect.id}`">{{ t('common.actions.save') }}</Button>
      <Button variant="ghost" size="sm" :disabled="busy"
              :data-testid="`defect-edit-cancel-${defect.id}`"
              @click="cancel">{{ t('common.actions.cancel') }}</Button>
      <span class="ds-hint">{{ t('misc.defect_symptom.hint') }}</span>
    </div>
    <DefectRefusal v-if="refusal" :refusal="refusal" :busy="busy"
                   :testid="`defect-edit-refusal-${defect.id}`" @remedy="onRemedy" />
  </form>
  <p
    v-else-if="editable"
    class="symptom ds-editable cursor-pointer hover:bg-[var(--color-surface-2)] focus-visible:outline-2 focus-visible:outline-blue-500"
    data-pl-part="symptom"
    role="button" tabindex="0" :title="t('misc.defect_symptom.click_to_edit')"
    :aria-label="t('misc.defect_symptom.edit_aria', { id: defect.id })"
    :data-testid="`defect-symptom-${defect.id}`"
    @click="start"
    @keydown.enter.self.prevent="start"
  ><DefectSymptomText :text="defect.symptom" :items="shown" :attached="attachedIdx" /></p>
  <p
    v-else
    class="symptom" :class="{ 'symptom-clamped': clamped }" data-pl-part="symptom"
    :title="clamped ? defect.symptom : undefined"
    :data-testid="`defect-symptom-${defect.id}`"
  ><DefectSymptomText :text="defect.symptom" :items="shown" :attached="attachedIdx" /></p>
</template>

<style scoped>
.symptom {
    max-width: 60rem; font-size: 13px; line-height: 1.5;
    color: var(--color-fg); white-space: pre-wrap; overflow-wrap: anywhere;
}
.symptom-clamped {
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.ds-editable {
    border-radius: var(--radius-md);
    margin: -0.15rem -0.3rem; padding: 0.15rem 0.3rem;
}
.ds-edit { display: flex; flex-direction: column; gap: 0.4rem; max-width: 60rem; }
.ds-edit .ds-field { margin-top: 0; }
.ds-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }
.ds-hint { font-size: 11px; color: var(--color-fg-faint); }

</style>

<script setup>
// The workbench row's verbs, on the row rather than behind ⋯ (`rowVerbs`).
// A verb that cannot be taken back is asked for once its argument is known,
// so the question names what it will do; a refusal is told on the row it
// refused, never as a page-level notice.
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import { refusalOf, runRemedy } from '../../composables/useDefectRemedy'
import { rowVerbs } from '../../utils/defectVerbs'
import { toBase64 } from '../../utils/attachmentFiles'
import Button from '../ui/Button.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import DefectActionForm from './DefectActionForm.vue'
import DefectMergePicker from './DefectMergePicker.vue'
import DefectRefusal from './DefectRefusal.vue'
import DefectTaskPicker from './DefectTaskPicker.vue'
import { FORMS } from './defectForms'

const props = defineProps({
  defect: { type: Object, required: true },
})
const emit = defineEmits(['changed'])

const router = useRouter()
const { t } = useI18n()
const { confirm } = useConfirm()

const form = ref('')
const value = ref('')
const busy = ref(false)
const refusal = ref(null)
const filePick = ref(null)

const id = computed(() => props.defect.id)
const vt = key => t(`misc.defect_actions.verb.${key}`)
const done = (key, params = {}) => t(`misc.defect_actions.done.${key}`, { id: id.value, ...params })

const LABEL = {
  fix_link: 'link_task', fix_clear: 'unlink_task', fix_move: 'move_task', snooze: 'snooze',
  unsnooze: 'unsnooze', merge: 'merge', decline: 'decline', reopen: 'reopen',
  restore: 'restore', attach: 'attach',
}
const RUN = {
  fix_link: () => reveal('fix-item'),
  fix_move: () => reveal('fix-item'),
  fix_clear: () => act(() => api.del(`/defects/${id.value}/fix-item`), () => done('unlinked')),
  snooze: () => post('snooze', () => done('snoozed')),
  unsnooze: () => post('unsnooze', () => done('unsnoozed')),
  restore: () => post('restore', () => done('restored')),
  reopen: () => reopen(),
  merge: () => reveal('merge'),
  decline: () => reveal('decline'),
  attribute: () => reveal('attribute'),
  attach: () => filePick.value?.click(),
}
// No verb is red at rest: merge and decline only open a form, and the step
// that commits them asks in a danger confirm.
const verbs = computed(() => rowVerbs(props.defect).map(verb => ({
  verb,
  label: verb === 'attribute'
    ? vt(props.defect.feature_id ? 'reattribute' : 'attribute') : vt(LABEL[verb]),
})))

// The forms whose send is destructive, and the sentence that asks for it.
const ASK = {
  merge: raw => [vt('merge'), t('misc.defect_row_verbs.merge_confirm', { id: id.value, into: raw }), true],
  decline: () => [vt('decline'), t('misc.defect_row_verbs.decline_confirm', { id: id.value }), true],
  attribute: raw => [vt('reattribute'), t('misc.defect_row_verbs.attribute_confirm', { id: id.value, feature: raw }), false],
}

// A re-read from elsewhere can move the row to another state; a form for a
// verb that state no longer offers must not stay on screen.
watch(() => rowVerbs(props.defect).join(), () => {
  form.value = ''
  refusal.value = null
})

function reveal(which) {
  form.value = form.value === which ? '' : which
  value.value = ''
  refusal.value = null
}

async function call(send) {
  busy.value = true
  refusal.value = null
  try {
    const body = await send()
    if (body?.ok !== false) return body
    refusal.value = refusalOf(body)
  } catch (e) {
    refusal.value = refusalOf(e?.message || String(e))
  } finally {
    busy.value = false
  }
  return null
}

async function act(send, message, info) {
  const body = await call(send)
  if (body) emit('changed', message(body), info?.(body))
  return body
}

const post = (verb, message) => act(() => api.post(`/defects/${id.value}/${verb}`), message)

async function reopen() {
  const ok = await confirm(vt('reopen'),
    t('misc.defect_actions.reopen_confirm', { id: id.value, round: props.defect.round + 1 }), true)
  if (ok) await post('reopen', body => done('reopened', { round: body.defect.round }))
}

async function submit(raw = value.value) {
  const which = form.value
  const spec = FORMS[which]
  if (!spec || spec.invalid(raw)) return
  if (ASK[which] && !(await confirm(...ASK[which](raw)))) return
  const merged = which === 'merge'
  const body = await act(() => spec.send(id.value, raw),
    reply => (merged ? done('merged', { into: reply.defect.id }) : spec.done(id.value)),
    reply => (merged ? { keeper: reply.defect.id } : undefined))
  if (body) form.value = ''
}

// The fix drift's two ways out; neither touches the defect, which stays open.
const reopenFixTask = () => act(() => api.patch(`/tasks/${props.defect.fix_task_id}`, { status: 'idea' }),
  () => done('fix_reopened', { task: props.defect.fix_task_id }))
const replaceFixTask = () => act(() => api.post(`/defects/${id.value}/fix-item`, { create: true }),
  body => done('fix_created', { task: body.defect.fix_task_id }))

async function attach(event) {
  const files = [...(event.target.files || [])]
  event.target.value = ''
  if (!files.length) return
  for (const file of files) {
    const sent = await call(async () => api.post(`/defects/${id.value}/attachments`,
                                                 { data_b64: await toBase64(file), filename: file.name }))
    if (!sent) return
  }
  emit('changed', t('misc.defect_actions.done.images_attached', { id: id.value, n: files.length }, files.length))
}

async function onRemedy(remedy) {
  if (remedy.verb === 'merge' && !(await confirm(...ASK.merge(remedy.args.into)))) return
  let result
  busy.value = true
  try {
    result = await runRemedy(remedy, { confirm })
  } catch (e) {
    refusal.value = refusalOf(e?.message || String(e))
    return
  } finally {
    busy.value = false
  }
  if (result.reveal === 'attribute') {
    if (String(result.defectId) === String(id.value)) reveal('attribute')
    else router.push(`/defects/${result.defectId}`)
    return
  }
  if (!result.ok) {
    if (result.refusal) refusal.value = result.refusal
    return
  }
  form.value = ''
  refusal.value = null
  emit('changed', result.message, result.keeper ? { keeper: result.keeper } : undefined)
}
</script>

<template>
  <div class="drv" data-pl-part="verbs" :data-testid="`defect-verbs-${defect.id}`">
    <div class="drv-row">
      <Button
        v-for="item in verbs" :key="item.verb"
        variant="secondary" size="sm" class="drv-verb" :disabled="busy"
        :data-testid="`defect-verb-${item.verb}-${defect.id}`"
        @click="RUN[item.verb]"
      >{{ item.label }}</Button>
      <template v-if="defect.fix_drift">
        <Button variant="secondary" size="sm" class="drv-verb" :disabled="busy"
                :data-testid="`defect-fix-reopen-${defect.id}`"
                @click="reopenFixTask">{{ t('misc.defect_actions.reopen_fix_task') }}</Button>
        <Button variant="secondary" size="sm" class="drv-verb" :disabled="busy"
                :data-testid="`defect-fix-replace-${defect.id}`"
                @click="replaceFixTask">{{ t('misc.defect_actions.create_fix_task') }}</Button>
      </template>
      <input
        ref="filePick" type="file" multiple class="sr-only"
        tabindex="-1" aria-hidden="true"
        :data-testid="`defect-attach-input-${defect.id}`"
        @change="attach"
      >
    </div>

    <DefectMergePicker
      v-if="form === 'merge'"
      :defect="defect" :busy="busy"
      @confirm="into => submit(String(into))"
      @cancel="form = ''"
    />
    <form v-else-if="form === 'attribute'" class="drv-form" @submit.prevent="submit()">
      <FeaturePicker
        v-model="value" class="drv-grow" :disabled="busy"
        :label="t('misc.defect_actions.feature_label')"
        :testid="`defect-attribute-picker-${defect.id}`"
      />
      <Button type="submit" size="sm" :disabled="busy || !value"
              :data-testid="`defect-attribute-submit-${defect.id}`">
        {{ t('misc.defect_actions.reattribute_id', { id: defect.id }) }}
      </Button>
    </form>
    <DefectTaskPicker
      v-else-if="form === 'fix-item'"
      v-model="value" :defect="defect" :busy="busy"
      @submit="submit()"
    />
    <DefectActionForm
      v-else-if="form"
      v-model="value"
      :form="form" :spec="FORMS[form]" :defect-id="defect.id" :busy="busy"
      @submit="submit()"
    />

    <DefectRefusal v-if="refusal" :refusal="refusal" :busy="busy"
                   :testid="`defect-refusal-${defect.id}`" @remedy="onRemedy" />
  </div>
</template>

<style scoped>
.drv { display: flex; flex-direction: column; gap: 0.4rem; min-width: 0; }
.drv-row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem; }
/* The design's row verb: a small framed button on paper, so six of them read
   as one toolbar under the report rather than six competing fills. */
.drv-verb {
    height: 1.625rem; padding-inline: 0.5625rem;
    border: 1px solid var(--color-border); background: var(--color-surface); box-shadow: none;
    border-radius: 4px; color: var(--color-fg); font-size: 12px; font-weight: 500;
}
.drv-verb:hover:not(:disabled) {
    background: var(--color-surface); border-color: var(--color-border-strong); color: var(--color-fg);
}
.drv-form {
    display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0.4rem;
    max-width: 44rem;
}
.drv-grow { flex: 1 1 16rem; min-width: 0; }
</style>

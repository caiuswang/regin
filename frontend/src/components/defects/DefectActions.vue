<script setup>
// The writes the ledger owns, one defect at a time.
//
// There is no bulk control anywhere on this page. Attribution is a human
// asserting which feature CAUSED a bug, and a checkbox column is how eight
// rows get one guessed parent — the exact corruption the NULL `feature_id`
// state exists to prevent.
//
// Neither the feature nor the missing check is ever pre-filled: both are the
// assertion this control exists to collect, and a default is an inference
// wearing a human's signature. An operator who cannot find the feature asks
// the agent outright (`autoAttribute`), and its pick and reason are flashed.
//
// What the row offers is the R5 matrix (`utils/defectVerbs.js`): one primary
// verb for its state, the rest behind ⋯. Every refusal is the server's own
// sentence, and one that names a way out carries it as a button.
import { computed, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import { refusalOf, runRemedy } from '../../composables/useDefectRemedy'
import { defectState, GROUP, MENU, PRIMARY } from '../../utils/defectVerbs'
import { toBase64 } from '../../utils/attachmentFiles'
import Button from '../ui/Button.vue'
import DropdownMenu from '../ui/DropdownMenu.vue'
import FeaturePicker from '../pipeline/FeaturePicker.vue'
import DefectActionForm from './DefectActionForm.vue'
import DefectMergePicker from './DefectMergePicker.vue'
import DefectRefusal from './DefectRefusal.vue'
import DefectTaskPicker from './DefectTaskPicker.vue'
import { FORMS } from './defectForms'

const props = defineProps({
  defect: { type: Object, required: true },
  canWrite: { type: Boolean, default: false },
})
const emit = defineEmits(['changed'])

const router = useRouter()
const { t } = useI18n()
const { confirm } = useConfirm()

const form = ref('')
const value = ref('')
const busy = ref(false)
const refusal = ref(null)
// Raised by a close on this page, never by arriving at an already-closed
// defect: the offer is the answer to "you just named a check — who writes
// it", and a row closed weeks ago is being read, not decided.
const offered = ref(false)
// The task this page just filed. Held here because a flash fades, and the
// row's "fix item" fact reads as a pointer that was always there.
const created = ref(null)
const filePick = ref(null)

const state = computed(() => defectState(props.defect))
// Only where Attribute is on offer: a declined row has no such verb, so the
// note would point at a control that is not there.
const attributeNote = computed(() => !props.defect.feature_id && !props.defect.fix_task_id
  && MENU[state.value].includes('attribute'))

const VERB = {
  attribute: d => ({ label: d.feature_id ? t('misc.defect_actions.verb.reattribute') : t('misc.defect_actions.verb.attribute'),
                     run: () => reveal('attribute'),
                     testid: `defect-attribute-reveal-${d.id}` }),
  close: () => ({ label: t('common.actions.close'), run: () => reveal('close') }),
  reopen: () => ({ label: t('misc.defect_actions.verb.reopen'), run: reopen }),
  restore: () => ({ label: t('misc.defect_actions.verb.restore'),
                    run: () => act('restore', 'misc.defect_actions.done.restored') }),
  unsnooze: () => ({ label: t('misc.defect_actions.verb.unsnooze'),
                     run: () => act('unsnooze', 'misc.defect_actions.done.unsnoozed') }),
  snooze: () => ({ label: t('misc.defect_actions.verb.snooze'),
                   run: () => act('snooze', 'misc.defect_actions.done.snoozed') }),
  decline: () => ({ label: t('misc.defect_actions.verb.decline'), run: () => reveal('decline') }),
  fix_create: d => ((d.fix_task_id || offered.value) ? null
    : { label: t('misc.defect_actions.create_fix_task'), run: createFixTask,
        testid: `defect-fix-create-row-${d.id}` }),
  fix_link: d => ({ label: d.fix_task_id ? t('misc.defect_actions.verb.move_task') : t('misc.defect_actions.verb.link_task'),
                    run: () => reveal('fix-item'), testid: `defect-fix-item-reveal-${d.id}` }),
  fix_clear: d => (d.fix_task_id ? { label: t('misc.defect_actions.verb.unlink_task'), run: clearFixTask } : null),
  merge: () => ({ label: t('misc.defect_actions.verb.merge'), run: () => reveal('merge'), testid: 'defect-merge-reveal' }),
  attach: () => ({ label: t('misc.defect_actions.verb.attach'), run: () => filePick.value?.click() }),
}

function verbItem(verb) {
  const spec = VERB[verb](props.defect)
  if (!spec) return null
  return { label: spec.label, onSelect: spec.run, disabled: busy.value,
           testid: spec.testid || `defect-verb-${verb}-${props.defect.id}` }
}

const primary = computed(() => verbItem(PRIMARY[state.value]))
// Attribute is the one verb an untriaged report waits on; the others are routine.
const primaryPart = computed(() => (state.value === 'untriaged' ? 'key--primary' : 'key'))

const menuItems = computed(() => {
  const items = []
  let group = null
  for (const verb of MENU[state.value]) {
    const item = verbItem(verb)
    if (!item) continue
    if (group !== null && GROUP[verb] !== group) items.push({ separator: true })
    group = GROUP[verb]
    items.push(item)
  }
  return items
})

function reveal(which) {
  form.value = form.value === which ? '' : which
  value.value = FORMS[form.value]?.initial?.(props.defect) ?? ''
  refusal.value = null
}

function refuse(body) {
  refusal.value = refusalOf(body)
}

async function call(send) {
  busy.value = true
  refusal.value = null
  try {
    const body = await send()
    if (body?.ok === false) {
      refuse(body)
      return null
    }
    return body
  } catch (e) {
    refuse(e?.message || String(e))
    return null
  } finally {
    busy.value = false
  }
}

async function act(verb, doneKey) {
  const body = await call(() => api.post(`/defects/${props.defect.id}/${verb}`))
  if (body) emit('changed', t(doneKey, { id: props.defect.id }))
}

async function submit(raw = value.value) {
  const which = form.value
  const spec = FORMS[which]
  if (!spec || spec.invalid(raw)) return
  const body = await call(() => spec.send(props.defect.id, raw))
  if (!body) return
  form.value = ''
  if (which === 'merge') {
    // The row this page named no longer exists — the store deletes the
    // duplicate — and the response carries the keeper.
    emit('changed', t('misc.defect_actions.done.merged', { id: props.defect.id, into: body.defect.id }),
         { keeper: body.defect.id })
    return
  }
  // Only a close raises the offer, and only when nothing is pointed at yet:
  // silently proposing a SECOND task is how the board grows duplicates.
  offered.value = which === 'close' && !props.defect.fix_task_id
  emit('changed', spec.done(props.defect.id))
}

// The check just named is a test somebody has to write, and this is the only
// moment anyone is looking at the defect knowing that.
async function createFixTask() {
  const body = await call(() => api.post(`/defects/${props.defect.id}/fix-item`, { create: true }))
  if (!body) return
  offered.value = false
  created.value = body.defect.fix_task_id
  emit('changed', t('misc.defect_actions.done.fix_created', { id: props.defect.id, task: body.defect.fix_task_id }))
}

// For the defect nobody can place: the agent names a live feature, the server
// refuses anything else, and the reason is flashed so the pick can be judged
// — and re-attributed by hand if it is wrong.
async function autoAttribute(fixTask) {
  const body = await call(() => api.post(`/defects/${props.defect.id}/auto-attribute`,
                                         { fix_task: fixTask }))
  if (!body) return
  form.value = ''
  offered.value = false
  const filedOk = fixTask && !body.fix_error
  if (filedOk) created.value = body.defect.fix_task_id
  if (body.fix_error) refuse(t('misc.defect_actions.auto.fix_refused', { why: body.fix_error }))
  const params = {
    id: props.defect.id,
    feature: body.defect.feature_title || t('misc.defect_actions.feature_fallback', { id: body.defect.feature_id }),
    task: body.defect.fix_task_id,
    reason: body.reason,
  }
  const variant = (filedOk ? 'filed' : 'plain') + (body.reason ? '_reason' : '')
  emit('changed', t(`misc.defect_actions.auto.${variant}`, params))
}

// The fix drift's two ways out: the task was not finished after all, or a
// fresh one takes over. Neither touches the defect — it stays open either way.
async function reopenFixTask() {
  const taskId = props.defect.fix_task_id
  const body = await call(() => api.patch(`/tasks/${taskId}`, { status: 'idea' }))
  if (body) emit('changed', t('misc.defect_actions.done.fix_reopened', { task: taskId, id: props.defect.id }))
}

async function clearFixTask() {
  const ok = await confirm(t('misc.defect_actions.verb.unlink_task'),
    t('misc.defect_actions.unlink_confirm', { id: props.defect.id, task: props.defect.fix_task_id }))
  if (!ok) return
  const body = await call(() => api.del(`/defects/${props.defect.id}/fix-item`))
  if (body) emit('changed', t('misc.defect_actions.done.unlinked', { id: props.defect.id }))
}

// Reopening is not undo: the round it bumps is a permanent figure on the
// feature that caused it, so it is asked for once, out loud.
async function reopen() {
  const ok = await confirm(
    t('misc.defect_actions.verb.reopen'),
    t('misc.defect_actions.reopen_confirm', { id: props.defect.id, round: props.defect.round + 1 }),
    true)
  if (!ok) return
  const body = await call(() => api.post(`/defects/${props.defect.id}/reopen`))
  if (body) emit('changed', t('misc.defect_actions.done.reopened', { id: props.defect.id, round: body.defect.round }))
}

async function attach(event) {
  const files = [...(event.target.files || [])]
  event.target.value = ''
  await attachFiles(files)
}

async function attachFiles(files) {
  if (!files.length) return
  for (const file of files) {
    const data_b64 = await toBase64(file)
    const body = await call(() => api.post(`/defects/${props.defect.id}/attachments`, { data_b64, filename: file.name }))
    if (!body) return
  }
  emit('changed', t('misc.defect_actions.done.images_attached', { id: props.defect.id, n: files.length }, files.length))
}

async function onRemedy(remedy) {
  busy.value = true
  const result = await runRemedy(remedy, { confirm }).finally(() => { busy.value = false })
  if (result.reveal === 'attribute') {
    if (String(result.defectId) === String(props.defect.id)) reveal('attribute')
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
  <div v-if="canWrite" class="acts">
    <div class="row" data-pl-part="verbs">
      <Button
        v-if="primary"
        variant="secondary" size="sm" :disabled="busy"
        :data-testid="`defect-primary-${defect.id}`"
        :data-pl-part="primaryPart"
        @click="primary.onSelect"
      >{{ primary.label }}</Button>
      <DropdownMenu :items="menuItems" align="start" :head="`D-${defect.id}`">
        <template #trigger>
          <Button variant="ghost" size="sm" class="ledger-reveal"
                  :aria-label="t('misc.defect_actions.more_aria', { id: defect.id })"
                  :data-testid="`defect-more-${defect.id}`" data-pl-part="key">⋯</Button>
        </template>
      </DropdownMenu>
      <template v-if="defect.fix_drift">
        <Button variant="secondary" size="sm" :disabled="busy"
                :data-testid="`defect-fix-reopen-${defect.id}`"
                @click="reopenFixTask">{{ t('misc.defect_actions.reopen_fix_task') }}</Button>
        <Button variant="secondary" size="sm" :disabled="busy"
                :data-testid="`defect-fix-replace-${defect.id}`"
                @click="createFixTask">{{ t('misc.defect_actions.create_fix_task') }}</Button>
      </template>
      <span v-if="attributeNote" class="note" data-pl-part="hint"
            :data-testid="`defect-fix-create-blocked-${defect.id}`">{{ t('misc.defect_actions.attribute_first') }}</span>
      <Button v-if="attributeNote" variant="secondary" size="sm" :disabled="busy"
              :data-testid="`defect-auto-attribute-fix-${defect.id}`"
              @click="autoAttribute(true)">{{ busy ? t('misc.defect_actions.attributing') : t('misc.defect_actions.auto_attribute_fix') }}</Button>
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
      @confirm="id => submit(String(id))"
      @cancel="form = ''"
    />
    <form v-else-if="form === 'attribute'" class="form" @submit.prevent="submit()">
      <FeaturePicker
        v-model="value" class="grow" :disabled="busy"
        :label="t('misc.defect_actions.feature_label')"
        :testid="`defect-attribute-picker-${defect.id}`"
      />
      <Button type="submit" size="sm" :disabled="busy || !value"
              :data-testid="`defect-attribute-submit-${defect.id}`">
        {{ t(defect.feature_id ? 'misc.defect_actions.reattribute_id' : 'misc.defect_actions.attribute_id', { id: defect.id }) }}
      </Button>
      <Button v-if="!defect.feature_id" type="button" variant="ghost" size="sm" :disabled="busy"
              :data-testid="`defect-auto-attribute-${defect.id}`"
              @click="autoAttribute(false)">{{ t('misc.defect_actions.auto_pick') }}</Button>
      <p class="hint">{{ FORMS.attribute.hint }}</p>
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

    <div v-if="offered" class="offer" role="status"
         :data-testid="`defect-fix-offer-${defect.id}`">
      <i18n-t keypath="misc.defect_actions.offer" tag="span" scope="global">
        <template #check><b>{{ defect.missing_check }}</b></template>
      </i18n-t>
      <Button
        variant="secondary" size="sm" :disabled="busy"
        :title="defect.feature_id ? '' : t('misc.defect_actions.offer_unattributed')"
        :data-testid="`defect-fix-create-${defect.id}`"
        @click="defect.feature_id ? createFixTask() : autoAttribute(true)"
      >{{ defect.feature_id ? t('misc.defect_actions.create_fix_task') : t('misc.defect_actions.auto_attribute_fix') }}</Button>
      <Button variant="ghost" size="sm" :disabled="busy"
              @click="offered = false">{{ t('misc.defect_actions.not_now') }}</Button>
    </div>

    <i18n-t v-if="created && created === defect.fix_task_id" keypath="misc.defect_actions.created"
            tag="p" class="created" role="status" scope="global"
            :data-testid="`defect-fix-created-${defect.id}`">
      <template #id>{{ defect.id }}</template>
      <template #task>
        <router-link :to="`/tasks/${created}`"><b>{{ t('misc.defect_actions.created_task', { id: created }) }}</b></router-link>
      </template>
      <template #feature>
        <router-link :to="`/features/${defect.feature_id}`">{{ defect.feature_title || t('misc.defect_actions.feature_fallback', { id: defect.feature_id }) }}</router-link>
      </template>
    </i18n-t>

    <DefectRefusal v-if="refusal" :refusal="refusal" :busy="busy"
                   :testid="`defect-refusal-${defect.id}`" @remedy="onRemedy" />
  </div>
</template>

<style scoped>
.acts { display: flex; flex-direction: column; gap: 0.4rem; }
.row { display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }
.note { font-size: 11.5px; color: var(--color-fg-faint); max-width: 44rem; }
.form {
    display: flex; flex-wrap: wrap; align-items: flex-start; gap: 0.4rem;
    max-width: 44rem;
}
.form .grow { flex: 1 1 16rem; }
.hint { flex-basis: 100%; font-size: 11px; color: var(--color-fg-faint); }
.offer {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.4rem;
    border-radius: var(--radius-lg); background: var(--color-surface-2);
    padding: 0.35rem 0.6rem; font-size: 11.5px; color: var(--color-fg-muted);
    max-width: 44rem;
}
.offer b { color: var(--color-fg); font-family: var(--font-mono, monospace); }
.created {
    border-radius: var(--radius-lg); background: var(--color-surface-2);
    padding: 0.35rem 0.6rem; font-size: 11.5px; color: var(--color-fg-muted);
    max-width: 44rem;
}
.created a { color: var(--color-primary); }
</style>

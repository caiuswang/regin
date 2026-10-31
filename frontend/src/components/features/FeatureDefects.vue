<script setup>
// The defects blamed on a feature — read here, reported through a dialog.
//
// The card draws no form of its own: `report` asks the page for the one defect
// dialog (the shell's, or the task page's local copy), so a report filed from
// this button carries the same fields — refs, suspect paths, images — as one
// filed from anywhere else, and its outcome is told the same way. The LIST is
// scoped by who is reading: the
// feature page reads `?feature_id=`, the task page passes `fixTaskId` and reads
// `?fix_item=` — a feature's defects are not every step's, and listing them on
// each step made every task look like the one that fixes them.
//
// The list is the point. A report that cannot be read back on the page that
// filed it is indistinguishable from one that was dropped.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Checkbox from '../ui/Checkbox.vue'
import Icon from '../ui/Icon.vue'
import DefectRow from '../defects/DefectRow.vue'
import DefectRowVerbs from '../defects/DefectRowVerbs.vue'
import { useRefResolve } from '../../composables/useRefResolve.js'
import { DEFECTS_ANCHOR, defectListLink, defectsLink } from '../../utils/featureLinks'

const props = defineProps({
  feature: { type: Object, default: null },
  canWrite: { type: Boolean, default: false },
  fixTaskId: { type: Number, default: null },
  // A selector the head's batch and Report verbs are teleported into, so a
  // page with a heading row of its own draws no second row above the list.
  actionsTarget: { type: String, default: null },
  // Drawn inside a host card instead of as a card of its own.
  bare: { type: Boolean, default: false },
})
// Any write here moves the page's figures (open/total, escapes, stage) and a
// row's write can file a task, so the page re-reads both on this.
const emit = defineEmits(['changed', 'report'])
const { t } = useI18n()

const outcome = ref('')
const items = ref([])
const total = ref(0)
const loading = ref(true)
const loadError = ref('')

// The list is bounded server-side now, so this panel can no longer claim to
// be "every defect blamed on this feature" without checking. It asks for the
// whole bound and says so when the ledger holds more — a truncated list that
// looks complete is worse than one that names its own edge.
const MAX_ROWS = 200

const isFeature = computed(() => Boolean(props.feature))
const byTask = computed(() => props.fixTaskId != null)
const scopeParam = computed(() => byTask.value
  ? `fix_item=${props.fixTaskId}` : `feature_id=${props.feature.id}`)
// The workbench draws every row's verbs on the row (F185); the task page
// keeps the defect's own primary-plus-menu actions.
const rowVerbsShown = computed(() => props.canWrite && !byTask.value)
const truncated = computed(() => total.value > items.value.length)
// One resolve for every row's fix task, not one per row.
const { items: fixItems } = useRefResolve(() => items.value
  .filter(d => d.fix_task_id).map(d => `task:${d.fix_task_id}`))

// Batching lives on this card and nowhere else: every row here is already
// blamed on one feature, so a checkbox cannot assert a cause the way one on
// the global list would. Only open, unlinked rows can join a new task.
const selected = ref([])
const blocking = ref([])
const batchError = ref('')
const batching = ref(false)
const selectable = d => props.canWrite && d.status === 'open' && !d.fix_task_id
const isSelected = id => selected.value.includes(id)

function toggle(id, on) {
  selected.value = on ? [...selected.value, id] : selected.value.filter(x => x !== id)
  if (!on) blocking.value = blocking.value.filter(x => x !== id)
}

function clearBatch() {
  selected.value = []
  blocking.value = []
  batchError.value = ''
}

async function createBatch() {
  batching.value = true
  batchError.value = ''
  blocking.value = []
  const ids = [...selected.value].sort((a, b) => a - b)
  try {
    const body = await api.post('/defects/fix-task', { defect_ids: ids })
    if (body?.ok === false) {
      batchError.value = body.msg
      blocking.value = body.body?.blocking || []
      return
    }
    selected.value = []
    await onRowChanged(t('misc.feature_defects.batched', { ids: ids.map(i => `#${i}`).join(', '), task: body.task_id }))
  } finally {
    batching.value = false
  }
}

// Re-read rather than patch: re-attributing a defect moves it off this
// feature, and splicing the row back would leave it listed under "every defect
// blamed on this feature" when it no longer is.
async function load() {
  if (!isFeature.value) {
    loading.value = false
    return
  }
  // A push re-read can still be in flight when the page moves to another
  // feature or task, so an answer for a scope this card has left is dropped.
  const want = scopeParam.value
  loading.value = true
  loadError.value = ''
  try {
    const body = await api.get(`/defects?${want}&size=${MAX_ROWS}&with_fix_state=1`)
    if (want !== scopeParam.value) return
    items.value = body.items || []
    total.value = body.pagination?.total ?? items.value.length
    const still = new Set(items.value.filter(selectable).map(d => d.id))
    selected.value = selected.value.filter(id => still.has(id))
    blocking.value = blocking.value.filter(id => still.has(id))
  } catch (e) {
    if (want === scopeParam.value) loadError.value = e?.message || String(e)
  } finally {
    if (want === scopeParam.value) loading.value = false
  }
}
// A different feature's rows are not this one's, so they go before the read
// rather than lingering under the new title until it lands.
// Two sources, not one getter returning an array: a fresh array every run
// would fire on each same-id re-fetch of the feature and unmount the rows,
// losing the notice a row's write just rendered.
watch([() => props.feature?.id, () => props.fixTaskId],
      () => { items.value = []; clearBatch(); load() }, { immediate: true })
defineExpose({ load })

async function onRowChanged(message) {
  if (message) outcome.value = message
  await load()
  emit('changed')
}
</script>

<template>
  <component
    :is="bare ? 'section' : Card" v-if="isFeature" :id="DEFECTS_ANCHOR"
    :class="{ 'is-workbench': !byTask, 'is-bare': bare }"
    data-testid="feature-defects"
  >
    <div :class="['td-head', { 'is-moved': actionsTarget }]">
      <h2 class="card-header">{{ byTask ? t('misc.feature_defects.title_task') : t('misc.feature_defects.title') }}</h2>
      <span class="td-spacer" />
      <Teleport :to="actionsTarget || 'body'" :disabled="!actionsTarget" defer>
        <div class="td-actions">
          <span v-if="selected.length" class="td-batch" data-testid="feature-defects-batch">
            <Button
              variant="primary" size="sm" :disabled="batching"
              data-testid="feature-defects-batch-create"
              @click="createBatch"
            >{{ t('misc.feature_defects.create_batch', { n: selected.length }) }}</Button>
            <Button variant="ghost" size="sm" :disabled="batching"
                    @click="clearBatch">{{ t('common.actions.clear') }}</Button>
          </span>
          <Button
            v-if="canWrite"
            variant="ghost" size="sm"
            data-testid="feature-report-defect"
            :aria-label="t('misc.feature_defects.report_aria', { title: feature.title })"
            @click="emit('report')"
          >
            <Icon name="alert-triangle" :size="12" />
            {{ t('misc.feature_defects.report') }}
          </Button>
        </div>
      </Teleport>
    </div>

    <p v-if="batchError" class="td-fail" role="alert"
       data-testid="feature-defects-batch-error">{{ batchError }}</p>

    <p v-if="outcome" class="td-note" role="status" data-testid="feature-defect-result">
      {{ outcome }}
    </p>

    <!-- Only before the first read: a re-read after a row's write keeps the
         rows mounted, so the task a row just filed stays named on it. -->
    <p v-if="loading && !items.length" class="td-note">{{ t('common.status.loading') }}</p>
    <p v-else-if="loadError" class="td-fail" role="alert">{{ loadError }}</p>
    <p v-else-if="!items.length" class="td-note" data-testid="feature-defects-empty">
      {{ byTask ? t('misc.feature_defects.empty_task')
        : t('misc.feature_defects.empty') }}
    </p>
    <ul v-else class="ledger-list ledger-grid" data-testid="feature-defects-list">
      <DefectRow
        v-for="defect in items"
        :key="defect.id"
        :defect="defect"
        :can-write="canWrite"
        :fix-items="fixItems"
        hide-feature
        flat
        collapsible
        :stacked="!byTask"
        :class="{ 'is-picked': isSelected(defect.id) }"
        @changed="onRowChanged"
      >
        <template v-if="selectable(defect)" #select>
          <Checkbox
            :model-value="isSelected(defect.id)"
            :data-testid="`defect-select-${defect.id}`"
            @update:model-value="on => toggle(defect.id, on)"
          ><span class="sr-only">{{ t('misc.feature_defects.select', { id: defect.id }) }}</span></Checkbox>
        </template>
        <template v-if="rowVerbsShown" #verbs>
          <DefectRowVerbs :defect="defect" @changed="onRowChanged" />
        </template>
        <template v-if="blocking.includes(defect.id)" #flags>
          <span class="td-blocking"
                :data-testid="`defect-blocking-${defect.id}`">{{ t('misc.feature_defects.blocking') }}</span>
        </template>
      </DefectRow>
    </ul>
    <i18n-t
      v-if="truncated" keypath="misc.feature_defects.truncated" tag="p" class="td-note" scope="global"
      data-testid="feature-defects-truncated"
    >
      <template #count>{{ items.length }}</template>
      <template #total>{{ total }}</template>
      <template #link>
        <router-link class="td-key" :to="defectListLink(feature.id)"
                     data-testid="feature-defects-full-list">{{ t('misc.feature_defects.full_list') }}</router-link>
      </template>
    </i18n-t>
    <p v-if="byTask" class="td-note">
      <router-link
        class="td-key" :to="defectsLink(feature.id)"
        data-testid="feature-defects-all-link"
      >{{ t('misc.feature_defects.all_link', { title: feature.title }) }}</router-link>
    </p>
  </component>
</template>

<style scoped>
/* On the workbench the section heading is the card's head, so the card is
   only the list's frame: rows run to its edges and own their padding. */
.card.is-workbench { padding: 0; overflow: hidden; }
.is-workbench .ledger-list { margin: 0; }
.is-workbench .ledger-list > :deep(.ledger-row) {
    padding: 0.875rem 1.125rem; gap: 0.625rem;
    border-bottom: 1px solid var(--color-border-subtle);
}
.is-workbench .ledger-list > :deep(.ledger-row:last-child) { border-bottom: 0; }
.is-workbench > .td-note, .is-workbench > .td-fail { margin: 0.6rem 1.125rem; }
.ledger-list > :deep(.ledger-row.is-picked) { background: var(--color-surface-2); }
/* The design's row type: the report in body size and regular weight, its id
   in the mono face, the facts under it at caption size. */
.is-workbench :deep(.ledger-id) {
    font-family: var(--font-mono); font-size: 12.5px; font-weight: 600; color: var(--color-fg-faint);
}
.card.is-workbench :deep(.head.is-stacked .line) { font-size: 14px; font-weight: 400; color: var(--color-fg); }
.card.is-workbench :deep(.head.is-stacked) { font-size: 12px; color: var(--color-fg-subtle); row-gap: 0.375rem; }
.card.is-workbench :deep(.head .ledger-tag) { font-size: 11.5px; font-weight: 500; padding: 1px 8px; }
.card.is-workbench :deep(.ledger-row[data-status="open"] [data-cell="status"] .ledger-tag) {
    background: var(--color-red-50); color: var(--color-red-700);
}
/* The fix task is a fact of the defect, so it reads as one: no frame, never
   wider than the meta line — its title is often the report's own sentence. */
.card.is-workbench :deep(.dfc[data-tone] .ref-chip) {
    max-width: 18rem; border-color: transparent; background: transparent;
    padding-inline: 0; color: var(--color-fg-subtle); font-size: 12px;
}
.td-head {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem;
    margin-bottom: 0.6rem;
}
.td-head.is-moved { display: none; }
.td-head .card-header { margin-bottom: 0; }
.is-bare { margin-top: 0.875rem; padding-top: 0.75rem; border-top: 1px solid var(--color-border); }
.is-bare .card-header { font-size: 0.75rem; }
.td-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
.td-key {
    font-family: var(--font-mono, monospace); font-size: 11.5px;
    color: var(--color-primary); text-decoration: none;
}
.td-key:hover { text-decoration: underline; }
.td-spacer { flex: 1 1 auto; }
.td-note {
    margin: 0.4rem 0 0; font-size: 11.5px; color: var(--color-fg-muted);
}
.td-batch { display: inline-flex; flex-wrap: wrap; align-items: center; gap: 0.4rem; }
.td-blocking {
    font-size: 11px; color: var(--color-red-700);
    background: var(--color-red-50); border-radius: 0.3rem;
    padding: 0 0.3rem;
}
.td-fail {
    margin: 0.4rem 0 0; font-size: 11.5px; color: var(--color-amber-800);
    background: var(--color-amber-50); border-radius: 0.4rem;
    padding: 0.25rem 0.45rem;
}
</style>

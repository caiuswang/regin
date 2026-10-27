<script setup>
// One feature's ledger, and the pipeline's single workbench for it.
//
// The stage leads, the figures follow, then the three edges the data layer
// always had and the browser never drew: the SPEC it was declared with, the
// TASKS that are its steps, and the DEFECTS blamed on it. The evidence is last
// because it is what the figures above are summing.
//
// Order is the argument. Spec before tasks before defects is intent, then the
// work, then what the work got wrong — and it is the order the page is read in
// when the question is "how is this going". Running a task is NOT here: the
// rows link to the task page, because a second copy of the run controls would
// be a second writer of one lifecycle.
//
// Everything on this page is local, including the stage. The one control that
// reaches a tracker is the refresh on a remotely-tracked feature, and it is a
// separate, explicit event — a native feature has no such control, because its
// stage is derived here.
import { computed, nextTick, provide, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import { useAttachedImages } from '../composables/useAttachedImages.js'
import { useBusyAction } from '../composables/useBusyAction'
import { useConfirm } from '../composables/useConfirm'
import { rememberedQuery } from '../composables/usePipelineTabState'
import { useDetailBack } from '../composables/useDetailBack'
import { usePipelineLive } from '../composables/usePipelineEvents'
import { usePipelineCreate } from '../composables/usePipelineCreate'
import { useTaskShortcuts } from '../composables/useTaskShortcuts'
import { useBreakpoint } from '../composables/useBreakpoint'
import {
  DEFECTS_ANCHOR, GRAPH_ANCHOR, IMAGES_ANCHOR, LEDGER_ANCHORS, RELATED_ANCHOR, SESSIONS_ANCHOR, SLICES_ANCHOR,
  SPEC_ANCHOR, TASKS_ANCHOR, reveal,
} from '../utils/featureLinks'
import { reopenMessage, shipMessage } from '../utils/featureConfirm'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import PipelineCreateButton from '../components/pipeline/PipelineCreateButton.vue'
import DeclareSessionDialog from '../components/features/DeclareSessionDialog.vue'
import FeatureDefects from '../components/features/FeatureDefects.vue'
import FeatureEvidence from '../components/features/FeatureEvidence.vue'
import FeatureFigures from '../components/features/FeatureFigures.vue'
import FeatureGraphPreview from '../components/features/FeatureGraphPreview.vue'
import FeatureRelated from '../components/features/FeatureRelated.vue'
import FeatureProjectPicker from '../components/features/FeatureProjectPicker.vue'
import FeatureImages from '../components/features/FeatureImages.vue'
import FeatureSlices from '../components/features/FeatureSlices.vue'
import FeatureSpec from '../components/features/FeatureSpec.vue'
import FeatureSectionNav from '../components/features/FeatureSectionNav.vue'
import FeatureStageLine from '../components/features/FeatureStageLine.vue'
import FeatureTasks from '../components/features/FeatureTasks.vue'


// The spec editor's focus layout leaves the page to the spec: set by the
// editor, read here to hide every other section and the section index.
const editorFocus = ref(false)
provide('editorFocus', editorFocus)
const route = useRoute()
const { t } = useI18n()
const featureId = computed(() => Number(route.params.id))
// The list you opened this row from, not the default one: the back link
// carries the query the tab was last left under, so a filter, a search or a
// scope survives the round trip. An arrival by deep link has none, and the
// bare path is the right answer there.
const back = useDetailBack(() => ({ to: { path: '/features', query: rememberedQuery('/features') }, label: t('pipeline.feature_ledger_view.back') }))

const ledger = ref(null)
const loading = ref(true)
const loadError = ref('')
const refreshing = ref(false)
const refreshFailed = ref('')
const tasksCard = ref(null)
const graphPreview = ref(null)
const defectsCard = ref(null)
const taskCount = ref(null)
// The preview's own node count: the nav entry is drawn exactly when the card is.
const graphCount = ref(0)
const declaring = ref(false)
const writeFailed = ref('')
const undeclareFailed = ref('')
const { busyAction, startBusy, stopBusy } = useBusyAction()
// One list for the two cards that show it. The spec editor writes
// `![](image:N)` references into prose the Images card holds the bytes for, so
// a second composable instance would let the reference and the thumbnail
// disagree about what is attached.
const {
  items: imageItems, busy: imagesBusy, error: imagesError,
  bind: bindImages, add: addImages, remove: removeImage,
} = useAttachedImages('features')
// `add` keeps its failure on the Images card and answers only what landed. A
// multi-image paste can do both at once, so the spec editor is handed the two
// together: references for what landed, the reason for what did not.
async function attachToSpec(source) {
  const taken = await addImages(source)
  return { taken, error: imagesError.value }
}
async function detachFromSpec(idx) {
  const item = imageItems.value.find(i => i.idx === idx && !i.pending)
  if (item) await removeImage(item)
}
const { confirm } = useConfirm()

const user = api.getStoredUser()
// The trace route is admin-only, and the declare endpoints are editor-level.
// Both are read off the stored role in the component — never off a field in
// the payload, which would make the payload vary by role.
const canOpenTrace = computed(() => user?.role === 'admin')
const canWrite = computed(() => user?.role !== 'viewer')
// `verbs` is the server's R2 table for this stage; the page only draws it.
const offers = (verb) => canWrite.value && (ledger.value?.verbs || []).includes(verb)

// An event re-read can still be in flight when the route moves to another
// feature, so every answer is checked against the id it was asked for.
async function load({ quiet = false } = {}) {
  const want = featureId.value
  if (!quiet) loading.value = true
  loadError.value = ''
  try {
    const body = await api.get(`/features/${want}`)
    if (want !== featureId.value) return
    ledger.value = body
    // Here and not on every `ledger` reassignment: a ship, a refresh or a
    // project edit returns the same attachments, and rebinding on each would
    // re-fetch every blob and blow away thumbnails the operator just added.
    // A quiet (event) re-read is the same case.
    if (!quiet) bindImages(ledger.value)
  } catch (e) {
    if (want === featureId.value) loadError.value = e?.message || String(e)
  } finally {
    if (want === featureId.value) loading.value = false
  }
}
watch(featureId, () => { taskCount.value = null; load() }, { immediate: true })
// The cards read their own lists, so a write made through the shell's dialogs
// (or anywhere else) reaches them only through this frame.
// The Tasks card and the graph preview draw one task set, so a write that
// moves one moves both.
const reloadTasks = () => Promise.all([tasksCard.value?.load(), graphPreview.value?.reload()])
const reloadAll = () => Promise.all([
  load({ quiet: true }), reloadTasks(), defectsCard.value?.load(),
])
usePipelineLive(reloadAll)

// Every create this page opens is for this feature — still a chip the
// operator can clear in the dialog. Its project rides along: a task starts
// there, and a defect names it.
const createPrefill = computed(() => {
  const l = ledger.value
  if (!l) return null
  return { feature: { id: l.id, title: l.title, project_id: l.project_id ?? null,
                      project_name: l.project_name ?? null } }
})
const { openCreate, created } = usePipelineCreate()
watch(created, (row) => { if (row) reloadAll() })
const { isMdUp } = useBreakpoint()
function create(kind) {
  if (canWrite.value && createPrefill.value) openCreate(kind, createPrefill.value)
}
useTaskShortcuts({ c: () => create('defect') })

// An arrival at `/features/12#feature-sessions` — the index's sessions count —
// has to land ON the evidence list, and the list does not exist until the
// ledger has drawn. The router declares no `scrollBehavior` and the page
// scrolls inside `.content-scroll`, so the hash is a linkable address and
// nothing more until something reveals it.
// Once per arrival, not once per render: `ledger` is reassigned by every
// refresh, ship and declare on this page, and an unguarded reveal would yank
// the reader back down to the evidence list after each of them.
let revealedHash = ''
function revealHash() {
  const anchor = route.hash.slice(1)
  if (!LEDGER_ANCHORS.includes(anchor) || revealedHash === route.hash) return
  revealedHash = route.hash
  nextTick(() => reveal(anchor))
}
watch(ledger, revealHash)
watch(() => route.hash, (hash) => {
  revealedHash = ''
  if (hash) revealHash()
})

// Every count is the one its section draws, off the payload that section
// draws from: the Tasks card's own list, the Images card's own items.
const sections = computed(() => {
  const l = ledger.value
  if (!l) return []
  const tc = taskCount.value
  return [
    ...(graphCount.value > 0
      ? [{ key: 'graph', anchor: GRAPH_ANCHOR, label: t('pipeline.feature_ledger_view.section.graph'), count: String(graphCount.value) }]
      : []),
    { key: 'spec', anchor: SPEC_ANCHOR, label: t('pipeline.feature_ledger_view.section.spec'),
      count: (l.body || '').trim() ? null : t('pipeline.feature_ledger_view.section.spec_empty') },
    { key: 'related', anchor: RELATED_ANCHOR, label: t('pipeline.feature_ledger_view.section.related'), count: relatedCount(l) },
    { key: 'slices', anchor: SLICES_ANCHOR, label: t('pipeline.feature_ledger_view.section.slices'), count: String(l.slice_tasks ?? 0) },
    { key: 'images', anchor: IMAGES_ANCHOR, label: t('pipeline.feature_ledger_view.section.images'), count: String(imageItems.value.length) },
    { key: 'tasks', anchor: TASKS_ANCHOR, label: t('pipeline.feature_ledger_view.section.tasks'), count: tc ? `${tc.done}/${tc.total}` : null },
    { key: 'defects', anchor: DEFECTS_ANCHOR, label: t('pipeline.feature_ledger_view.section.defects'),
      count: `${l.defects.open}/${l.defects.total}` },
    { key: 'sessions', anchor: SESSIONS_ANCHOR, label: t('pipeline.feature_ledger_view.section.sessions'), count: String(l.sessions.rows.length) },
  ]
})

function relatedCount(l) {
  const n = ['follows', 'followed_by', 'related']
    .reduce((sum, key) => sum + (l.links?.[key]?.length || 0), 0)
  return n ? String(n) : null
}

// A follow-up names this feature as the phase it comes after; the shell's
// dialog writes the link with the row and lands on the new feature.
function newFollowUp() {
  const l = ledger.value
  if (canWrite.value && l) openCreate('feature', { follows: { id: l.id, title: l.title, project_id: l.project_id ?? null } })
}

async function refreshStage() {
  refreshing.value = true
  refreshFailed.value = ''
  const body = await api.post(`/features/${featureId.value}/refresh`)
  refreshing.value = false
  if (body?.ok === false) {
    // Never empty: an empty reason renders no note at all, and a failed
    // refresh that renders nothing is indistinguishable from one that worked.
    // Deliberately not "unreachable": a refusal and a missing issue are
    // different facts, and the server's own sentence distinguishes them.
    refreshFailed.value = body.msg || t('pipeline.feature_ledger_view.error.tracker_silent')
    return
  }
  ledger.value = body
}

// `api.post` reports a refusal by RETURNING `{ ok: false, msg }`, never by
// throwing. Assigning that envelope straight into `ledger` replaced the whole
// page with an error object — every figure below read `undefined` and the
// stage line threw — so a 404 on the ship destroyed the page it was fired
// from. The check its two siblings already carried, and one busy flag so the
// append-only log cannot take a second event from a double click.
async function write(action, path) {
  writeFailed.value = ''
  startBusy(action)
  try {
    // A REFUSAL returns `{ ok: false }`; an unreachable server THROWS. Both
    // have to clear the flag, or the control that fired the write stays
    // disabled with nothing on screen to say why — a dead row is worse than
    // the refusal it was hiding.
    const body = await api.post(`/features/${featureId.value}${path}`)
    if (body?.ok === false) {
      writeFailed.value = body.msg || t(`pipeline.feature_ledger_view.error.refused.${action}`)
      return
    }
    ledger.value = body
  } catch (e) {
    writeFailed.value = t(`pipeline.feature_ledger_view.error.unsent.${action}`, { error: e?.message || e })
  } finally {
    stopBusy()
  }
}

async function ship() {
  const agreed = await confirm(
    t('pipeline.feature_ledger_view.confirm.ship'), shipMessage(ledger.value?.title, ledger.value?.ship_check))
  if (agreed) await write('ship', '/ship')
}

async function reopen() {
  const agreed = await confirm(
    t('pipeline.feature_ledger_view.confirm.reopen'), reopenMessage(ledger.value?.title, ledger.value?.stage?.stage))
  if (agreed) await write('reopen', '/reopen')
}

// Confirmed, because it is the one act on this page that ends a feature's
// life: `abandoned` is a stage nothing walks back, and the endpoint has been
// reachable from the CLI alone since it was written.
async function abandon() {
  const agreed = await confirm(
    t('pipeline.feature_ledger_view.confirm.abandon'),
    t('pipeline.feature_ledger_view.confirm.abandon_body', { title: ledger.value?.title }),
    true)
  if (!agreed) return
  await write('abandon', '/abandon')
}

// Confirmed: withdrawing a declaration also drops the primary flag, which
// moves this session's money to whichever feature holds it next. A refusal
// renders in the Sessions card beside the row's control; routed through
// `loadError` it replaced the whole page, ledger included.
async function undeclare(row) {
  const agreed = await confirm(
    t('pipeline.feature_ledger_view.confirm.unattribute'),
    t('pipeline.feature_ledger_view.confirm.unattribute_body', { trace: row.short_trace || row.trace_id }),
    true)
  if (!agreed) return
  undeclareFailed.value = ''
  try {
    const body = await api.del(
      `/features/${featureId.value}`
      + `/attribute/${encodeURIComponent(row.trace_id)}`)
    if (body?.ok === false) {
      undeclareFailed.value = body.msg || t('pipeline.feature_ledger_view.error.undeclare_refused')
      return
    }
  } catch (e) {
    undeclareFailed.value = t('pipeline.feature_ledger_view.error.undeclare_unsent', { error: e?.message || e })
    return
  }
  await load()
}

// A tail append answers with the ledger it wrote; a transcribe or an arm
// changes only the task-side figures, which a re-read picks up.
async function onSlicesChanged(fresh) {
  if (fresh) {
    ledger.value = fresh
    reloadTasks()
    return
  }
  await onDefectsChanged()
}

// Not `load()`: that rebinds the image list, re-fetching every blob and
// dropping thumbnails the operator just added.
async function onDefectsChanged() {
  reloadTasks()
  try {
    ledger.value = await api.get(`/features/${featureId.value}`)
  } catch (e) {
    writeFailed.value = t('pipeline.feature_ledger_view.error.reread', { error: e?.message || e })
  }
}

function onDeclared() {
  declaring.value = false
  load()
}
</script>

<template>
  <div :class="['ledger space-y-4 p-4', { 'is-editor-focus': editorFocus }]">
    <Teleport v-if="canWrite && ledger" defer to="#pipeline-actions">
      <PipelineCreateButton kind="defect" testid="feature-new-defect" :prefill="createPrefill" />
    </Teleport>

    <router-link v-slot="{ href }" :to="back.to.value" custom>
      <a :href="href" class="back focus-visible:outline-2 focus-visible:outline-blue-500" data-testid="detail-back" @click="back.go">
        <Icon name="chevron-left" :size="14" />{{ back.label.value }}
      </a>
    </router-link>

    <p v-if="loading" class="text-sm text-slate-500">{{ t('common.status.loading') }}</p>
    <p
      v-else-if="loadError"
      class="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700"
      role="alert"
    >{{ loadError }}</p>

    <template v-else-if="ledger">
      <FeatureStageLine
        :feature-id="ledger.id"
        :title="ledger.title"
        :external-ref="ledger.external_ref"
        :external-url="ledger.external_url"
        :stage="ledger.stage"
        :synced-at="ledger.synced_at"
        :refreshing="refreshing"
        :failed="refreshFailed || ledger.sync_error"
        :live="ledger.stage_live"
        :can-refresh="canWrite && !ledger.stage_live"
        :can-ship="offers('ship')"
        :can-abandon="offers('abandon')"
        :can-reopen="offers('reopen')"
        :can-rename="canWrite && ledger.stage_live"
        :next-step="ledger.next_step"
        :busy="busyAction"
        @refresh="refreshStage"
        @ship="ship"
        @abandon="abandon"
        @reopen="reopen"
        @renamed="ledger = $event"
      >
        <template #project>
          <FeatureProjectPicker
            :feature-id="ledger.id"
            :project-id="ledger.project_id"
            :project-name="ledger.project_name"
            :can-write="canWrite"
            @saved="ledger = $event"
          />
        </template>
      </FeatureStageLine>

      <FeatureSectionNav :entries="sections" end-id="feature-end">
        <template v-if="canWrite">
          <Button
            variant="ghost" size="sm" data-testid="section-nav-report-defect"
            :aria-label="t('pipeline.feature_ledger_view.nav.report_defect_aria', { title: ledger.title })"
            @click="create('defect')"
          >
            <Icon name="alert-triangle" :size="12" />
            <span v-if="isMdUp">{{ t('pipeline.feature_ledger_view.nav.report_defect') }}</span>
          </Button>
          <Button
            variant="ghost" size="sm" data-testid="section-nav-new-task"
            :aria-label="t('pipeline.feature_ledger_view.nav.new_task_aria', { title: ledger.title })"
            @click="create('task')"
          >
            <Icon name="plus" :size="12" />
            <span v-if="isMdUp">{{ t('pipeline.feature_ledger_view.nav.new_task') }}</span>
          </Button>
          <Button
            variant="ghost" size="sm" data-testid="section-nav-new-follow-up"
            :aria-label="t('pipeline.feature_ledger_view.nav.new_follow_up_aria', { title: ledger.title })"
            @click="newFollowUp"
          >
            <Icon name="arrow-right" :size="12" />
            <span v-if="isMdUp">{{ t('pipeline.feature_ledger_view.nav.new_follow_up') }}</span>
          </Button>
        </template>
      </FeatureSectionNav>

      <!-- Beside the control that failed, never a toast: a refused ship has to
           be readable next to the stage it did not change. -->
      <p
        v-if="writeFailed"
        class="rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700"
        role="alert"
      >{{ writeFailed }}</p>

      <FeatureFigures :ledger="ledger" />

      <FeatureGraphPreview ref="graphPreview" :feature-id="ledger.id" @counted="graphCount = $event" />

      <FeatureSpec
        :feature-id="ledger.id"
        :body="ledger.body"
        :images="imageItems"
        :can-write="canWrite"
        :attach="attachToSpec"
        :detach="detachFromSpec"
        :tracked="!ledger.stage_live"
        :tracker="ledger.origin"
        :external-url="ledger.external_url"
        :project="ledger.project_id"
        :title="ledger.title"
        @saved="ledger = $event"
      />

      <FeatureRelated
        :feature-id="ledger.id"
        :links="ledger.links || {}"
        :referenced-by="ledger.referenced_by || []"
        :can-write="canWrite"
        @changed="onDefectsChanged"
      />

      <FeatureSlices
        :feature-id="ledger.id"
        :body="ledger.body || ''"
        :can-write="canWrite"
        :tracked="!ledger.stage_live"
        :project-id="ledger.project_id"
        :branch="ledger.branch || null"
        @changed="onSlicesChanged"
        @branch-saved="ledger = $event"
      />

      <FeatureImages
        :items="imageItems"
        :busy="imagesBusy"
        :error="imagesError"
        :can-write="canWrite"
        @pick="addImages"
        @remove="removeImage"
      />

      <FeatureTasks
        ref="tasksCard"
        :feature-id="ledger.id" :can-write="canWrite"
        :has-slices="ledger.slice_tasks > 0"
        :project-id="ledger.project_id"
        :sessions="ledger.sessions.rows"
        :can-open-trace="canOpenTrace"
        @counted="taskCount = $event"
        @new-task="create('task')"
      />

      <FeatureDefects ref="defectsCard" :feature="ledger" :can-write="canWrite"
                      @changed="onDefectsChanged" @report="create('defect')" />

      <section class="card">
        <header class="mb-2 flex items-center justify-between gap-3">
          <div>
            <h2 class="h2">{{ t('pipeline.feature_ledger_view.sessions.title') }}</h2>
            <p class="h2-sub">{{ t('pipeline.feature_ledger_view.sessions.sub') }}</p>
          </div>
          <Button
            v-if="canWrite"
            variant="secondary"
            size="sm"
            :aria-label="t('pipeline.feature_ledger_view.sessions.declare')"
            @click="declaring = true"
          >
            <Icon name="plus" :size="12" /> {{ t('pipeline.feature_ledger_view.sessions.declare') }}
          </Button>
        </header>
        <!-- The same gaps the sessions figure counts, deliberately. They are
             not a duplicate: the figure states the count, and once a gap
             outnumbers the rows it qualifies the list has to show it at the
             size of the thing it is missing. The two must reconcile — a
             qualifier that disagrees with its own evidence is the defect this
             page exists to prevent. -->
        <p
          v-if="undeclareFailed"
          class="mb-2 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700"
          role="alert"
          data-testid="undeclare-refusal"
        >{{ undeclareFailed }}</p>
        <FeatureEvidence
          :rows="ledger.sessions.rows"
          :gaps="ledger.sessions.gaps"
          :can-open-trace="canOpenTrace"
          :can-undeclare="canWrite"
          @undeclare="undeclare"
        />
      </section>
      <div id="feature-end" aria-hidden="true"></div>
    </template>

    <DeclareSessionDialog
      v-if="declaring && ledger"
      :feature-id="ledger.id"
      :declared="ledger.sessions.rows"
      @close="declaring = false"
      @declared="onDeclared"
    />
  </div>
</template>

<style scoped>
.ledger.is-editor-focus > :deep(:not(:has(.md-editor.is-focus))) { display: none; }
/* A jump lands the section under the sticky index, not behind it. */
.ledger :deep(:is(#feature-graph, #feature-spec, #feature-related, #slices, #feature-images, #feature-tasks,
                  #feature-defects, #feature-sessions)) {
    scroll-margin-top: 3.25rem;
}
.back {
    display: inline-flex; align-items: center; gap: 0.25rem;
    font-size: 0.875rem; font-weight: 600; color: var(--color-fg-subtle);
    text-decoration: none;
}
.back:hover { color: var(--color-fg); }
.back:focus-visible { outline: 2px solid var(--color-blue-500); }
.card {
    border: 1px solid var(--color-border); border-radius: var(--radius-xl);
    background: var(--color-surface); padding: 1rem 1.1rem;
}
.h2 { font-size: 0.9rem; font-weight: 600; color: var(--color-fg); }
.h2-sub { font-size: 11.5px; color: var(--color-fg-subtle); }
</style>

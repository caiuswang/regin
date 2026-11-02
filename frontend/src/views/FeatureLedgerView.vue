<script setup>
// One feature's page: the controller its two readings share.
//
// The OVERVIEW (`/features/:id`) is what the feature is and where it stands —
// the spec, its tasks, the next step and three facts. The WORKBENCH
// (`/features/:id/workbench`) is where it is worked: slices, tasks, branch,
// defects, sessions, related. Both are child routes of this view, which owns
// the ledger, the shared image list and every write, and hands them down by
// `provide` — so a ship fired from either reading is one write, with one
// confirm and one refusal path.
//
// Everything on this page is local, including the stage. The one control that
// reaches a tracker is the refresh on a remotely-tracked feature, and it is a
// separate, explicit event — a native feature has no such control, because its
// stage is derived here.
import { computed, provide, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import { useAttachments } from '../composables/useAttachments.js'
import { useBusyAction } from '../composables/useBusyAction'
import { useConfirm } from '../composables/useConfirm'
import { rememberedQuery } from '../composables/usePipelineTabState'
import { useDetailBack } from '../composables/useDetailBack'
import { usePipelineLive } from '../composables/usePipelineEvents'
import { usePipelineCreate } from '../composables/usePipelineCreate'
import { useTaskShortcuts } from '../composables/useTaskShortcuts'
import { reopenMessage, shipMessage } from '../utils/featureConfirm'
import Icon from '../components/ui/Icon.vue'
import PipelineCreateButton from '../components/pipeline/PipelineCreateButton.vue'
import DeclareSessionDialog from '../components/features/DeclareSessionDialog.vue'
import FeatureArchiveBanner from '../components/features/FeatureArchiveBanner.vue'
import FeatureArchiveDialog from '../components/features/FeatureArchiveDialog.vue'
import { LEDGER_KEY, WORKBENCH_ANCHORS } from '../components/features/ledgerContext.js'

// The spec editor's focus layout leaves the page to the spec: set by the
// editor, read by each reading to hide everything else.
const editorFocus = ref(false)
const VIEWS = ['overview', 'workbench']
provide('editorFocus', editorFocus)
const route = useRoute()
const router = useRouter()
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
const declaring = ref(false)
const writeFailed = ref('')
const undeclareFailed = ref('')
const { busyAction, startBusy, stopBusy } = useBusyAction()
// One list for the two places that show it. The spec editor writes
// `![](image:N)` references into prose the Images section holds the bytes
// for, so a second composable instance would let the reference and the
// thumbnail disagree about what is attached.
const images = useAttachments('features')
// `add` keeps its failure on the Images section and answers only what landed.
// A multi-image paste can do both at once, so the spec editor is handed the
// two together: references for what landed, the reason for what did not.
async function attachToSpec(source) {
  const taken = await images.add(source)
  return { taken, error: images.error.value }
}
async function detachFromSpec(idx) {
  const item = images.items.value.find(i => i.idx === idx && !i.pending)
  if (item) await images.remove(item)
}
const { confirm } = useConfirm()

const user = api.getStoredUser()
// The trace route is admin-only, and the declare endpoints are editor-level.
// Both are read off the stored role in the component — never off a field in
// the payload, which would make the payload vary by role.
const canOpenTrace = computed(() => user?.role === 'admin')
const roleCanWrite = user?.role !== 'viewer'
// An archived feature refuses every write but unarchive server-side, so the
// page reads it as read-only rather than drawing controls that answer 409.
const archived = computed(() => ledger.value?.archive_state === 'archived')
const canWrite = computed(() => roleCanWrite && !archived.value)
const archiving = ref(false)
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
    if (!quiet) images.bind(ledger.value)
  } catch (e) {
    if (want === featureId.value) loadError.value = e?.message || String(e)
  } finally {
    if (want === featureId.value) loading.value = false
  }
}
// The archive confirm answers for one feature; a route to another closes it
// rather than leaving the first one's preview under the second one's title.
watch(featureId, () => { archiving.value = false; load() }, { immediate: true })

// The sections read their own lists, so a write made through the shell's
// dialogs (or anywhere else) reaches them only through this frame. Each
// reading registers the lists it draws while it is mounted.
const reloaders = new Set()
function onReload(fn) {
  reloaders.add(fn)
  return () => reloaders.delete(fn)
}
const reloadLists = () => Promise.all([...reloaders].map(fn => fn()))
const reloadAll = () => Promise.all([load({ quiet: true }), reloadLists()])
usePipelineLive(reloadAll)

// A hash only the workbench draws, arriving on the overview — a `next_step`
// target, an old `#feature-sessions` link — moves to the workbench, where
// that reading lands it.
watch(() => [route.name, route.hash], ([name, hash]) => {
  if (name === 'feature-ledger' && WORKBENCH_ANCHORS.includes(hash.slice(1))) {
    router.replace({ name: 'feature-workbench', params: route.params, query: route.query, hash })
  }
}, { immediate: true })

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
function create(kind) {
  if (canWrite.value && createPrefill.value) openCreate(kind, createPrefill.value)
}
useTaskShortcuts({ c: () => create('defect') })

// A follow-up names this feature as the phase it comes after; the shell's
// dialog writes the link with the row and lands on the new feature.
function newFollowUp() {
  const l = ledger.value
  if (canWrite.value && l) openCreate('feature', { follows: { id: l.id, title: l.title, project_id: l.project_id ?? null } })
}

async function refreshStage() {
  refreshing.value = true
  refreshFailed.value = ''
  let body
  try {
    body = await api.post(`/features/${featureId.value}/refresh`)
  } catch (e) {
    refreshFailed.value = e?.message || t('pipeline.feature_ledger_view.error.tracker_silent')
    return
  } finally {
    refreshing.value = false
  }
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
// throwing; an unreachable server THROWS. Both clear the busy flag, or the
// control that fired the write stays disabled with nothing on screen to say
// why. One busy flag, so the append-only log cannot take a second event from
// a double click.
async function write(action, path) {
  writeFailed.value = ''
  startBusy(action)
  try {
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
// life: `abandoned` is a stage nothing walks back.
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
// renders in the Sessions section beside the row's control, never in place
// of the page.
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

// Not `load()`: that rebinds the image list, re-fetching every blob and
// dropping thumbnails the operator just added.
async function reread() {
  reloadLists()
  try {
    ledger.value = await api.get(`/features/${featureId.value}`)
  } catch (e) {
    writeFailed.value = t('pipeline.feature_ledger_view.error.reread', { error: e?.message || e })
  }
}

// A transcribe or an arm changes only the task-side figures, which a re-read
// picks up.
function onSlicesChanged() {
  return reread()
}

function onDeclared() {
  declaring.value = false
  load()
}

// The verbs answer a state, not a ledger; a re-read brings the page, its
// lists and its controls back in line with it.
const onArchiveChanged = () => reread()

provide(LEDGER_KEY, {
  ledger, featureId, canWrite, canOpenTrace, offers, busyAction,
  refreshing, refreshFailed, writeFailed, undeclareFailed, editorFocus,
  images, attachToSpec, detachFromSpec,
  setLedger: (fresh) => { ledger.value = fresh },
  onReload, reread, onSlicesChanged,
  create, newFollowUp, refreshStage, ship, reopen, abandon, undeclare,
  declare: () => { declaring.value = true },
  archive: () => { archiving.value = true },
})
</script>

<template>
  <div :class="['ledger skin-feature p-4', { 'is-editor-focus': editorFocus, 'is-workbench': route.name === 'feature-workbench' }]" data-pl-part="ledger-page">
    <Teleport v-if="canWrite && ledger" defer to="#pipeline-actions">
      <PipelineCreateButton kind="defect" testid="feature-new-defect" :prefill="createPrefill" />
    </Teleport>

    <div class="ledger-top" data-pl-part="ledger-top">
      <router-link v-slot="{ href }" :to="back.to.value" custom>
        <a :href="href" class="back focus-visible:outline-2 focus-visible:outline-blue-500" data-testid="detail-back" data-pl-part="ledger-back" @click="back.go">
          <Icon name="chevron-left" :size="14" />{{ back.label.value }}
        </a>
      </router-link>
      <!-- The two readings of one feature. Replace, not push: switching
           reading is not a place Back should step through. -->
      <nav v-if="ledger" class="views" :aria-label="t('pipeline.feature_ledger_view.view.aria')">
        <router-link
          v-for="v in VIEWS" :key="v"
          :to="{ name: `feature-${v === 'overview' ? 'ledger' : v}`, params: { id: featureId } }"
          replace
          class="view-link focus-visible:outline-2 focus-visible:outline-blue-500"
          data-pl-part="view-link"
          :aria-current="route.name === `feature-${v === 'overview' ? 'ledger' : v}` ? 'page' : undefined"
          :data-testid="`feature-view-${v}`"
        >{{ t(`pipeline.feature_ledger_view.view.${v}`) }}</router-link>
      </nav>
    </div>

    <p v-if="loading" class="mt-4 text-sm text-slate-500">{{ t('common.status.loading') }}</p>
    <p
      v-else-if="loadError"
      class="mt-4 rounded-lg bg-red-50 px-3 py-2 text-sm text-red-700"
      role="alert"
    >{{ loadError }}</p>

    <template v-else-if="ledger">
      <FeatureArchiveBanner
        v-if="archived"
        :feature-id="ledger.id"
        :archived-at="ledger.archived_at"
        :can-write="roleCanWrite"
        @unarchived="onArchiveChanged"
      />
      <router-view />
    </template>

    <DeclareSessionDialog
      v-if="declaring && ledger"
      :feature-id="ledger.id"
      :declared="ledger.sessions.rows"
      @close="declaring = false"
      @declared="onDeclared"
    />
    <FeatureArchiveDialog
      v-if="ledger"
      v-model:open="archiving"
      :feature-id="ledger.id"
      :title="ledger.title"
      :can-open-trace="canOpenTrace"
      @archived="onArchiveChanged"
    />
  </div>
</template>

<style scoped>
.ledger.is-editor-focus > .ledger-top { display: none; }
.ledger-top { display: flex; align-items: center; justify-content: space-between; gap: 1rem; }
.views { display: flex; gap: 0.25rem; }
/* The current reading reads as an underlined word. */
.view-link {
    padding: 0.2rem 0.15rem; margin-inline: 0.4rem;
    font-size: 0.8125rem; font-weight: 500; color: var(--color-fg-muted); text-decoration: none;
}
.view-link:hover { color: var(--color-fg); }
.view-link[aria-current="page"] {
    color: var(--color-fg); font-weight: 600; box-shadow: inset 0 -2px 0 var(--skin-ink);
}
.back {
    display: inline-flex; align-items: center; gap: 0.25rem;
    font-size: 0.875rem; font-weight: 600; color: var(--color-fg-subtle);
    text-decoration: none;
}
.back:hover { color: var(--color-fg); }
.back:focus-visible { outline: 2px solid var(--color-blue-500); }
.ledger.is-workbench { border-radius: 0.5rem; }
</style>

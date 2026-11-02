<script setup>
// The overview: what the feature is and where it stands.
//
// Intent first — the title, one sentence, the spec, the tasks it was cut
// into — and beside it what is owed next and three facts. Everything the
// feature is WORKED through (slices, branch, defects, sessions, related) is
// the workbench's; the strip links there without counts, because a count
// here would be a second copy of the one the workbench draws. The task list
// here is read-only: no checkboxes, menus or launch — those are the
// workbench's.
//
// One create button, "New follow-up", because a follow-up is about the
// feature as a whole; report-a-defect stays on `c` and in the shell's action
// slot, and every other create sits in the workbench section it adds to.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import FeatureFacts from './FeatureFacts.vue'
import FeatureFactsMini from './FeatureFactsMini.vue'
import FeatureSectionNav from './FeatureSectionNav.vue'
import FeatureSpec from './FeatureSpec.vue'
import FeatureStageRow from './FeatureStageRow.vue'
import FeatureTitle from './FeatureTitle.vue'
import TaskStatusIcon from '../tasks/TaskStatusIcon.vue'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import {
  DEFECTS_ANCHOR, SESSIONS_ANCHOR, SLICES_ANCHOR, SPEC_ANCHOR, TASKS_ANCHOR, reveal,
} from '../../utils/featureLinks'
import { specSummary } from './specParts.js'
import { useArrivalHash, useFeatureTasks, useLedger } from './ledgerContext.js'

const {
  ledger, featureId, canWrite, refreshing, editorFocus, images, attachToSpec, detachFromSpec,
  setLedger, onReload, newFollowUp,
} = useLedger()
const { t, te } = useI18n()
const l = computed(() => ledger.value)

const summary = computed(() => specSummary(l.value.body))

const tasks = useFeatureTasks(featureId, onReload)
const TASK_LIMIT = 8
const shownTasks = computed(() => (tasks.value || []).slice(0, TASK_LIMIT))
const hiddenTasks = computed(() => (tasks.value?.length || 0) > TASK_LIMIT)
const tasksLink = computed(() => ({
  name: 'feature-workbench', params: { id: l.value.id }, hash: `#${TASKS_ANCHOR}`,
}))
const statusLabel = (status) => (te(`pipeline.task_status.${status}`) ? t(`pipeline.task_status.${status}`) : status)

const entries = computed(() => {
  const wb = (key, anchor) => ({
    key: `wb-${key}`, label: t(`pipeline.feature_ledger_view.section.${key}`),
    to: { name: 'feature-workbench', params: { id: l.value.id }, hash: `#${anchor}` },
  })
  return [
    { key: 'spec', anchor: SPEC_ANCHOR, label: t('pipeline.feature_ledger_view.section.spec') },
    { key: 'workbench', divider: true, label: t('pipeline.feature_ledger_view.view.workbench') },
    wb('tasks', TASKS_ANCHOR),
    wb('defects', DEFECTS_ANCHOR),
    wb('sessions', SESSIONS_ANCHOR),
    wb('slices', SLICES_ANCHOR),
  ]
})

useArrivalHash(ledger, [SPEC_ANCHOR], reveal)

// Linear's properties panel, not a fixed column: the rail rides beside the
// reading as it scrolls, and folding it gives the spec the whole width. The
// choice is the reader's across features, so it is kept per browser.
const RAIL_KEY = 'regin.featureOverview.railHidden'
const readRailHidden = () => {
  try { return localStorage.getItem(RAIL_KEY) === '1' } catch { return false }
}
const railHidden = ref(readRailHidden())
watch(railHidden, (hidden) => {
  try { localStorage.setItem(RAIL_KEY, hidden ? '1' : '0') } catch { /* storage off: session-only */ }
})
</script>

<template>
  <div :class="['ov', { 'is-editor-focus': editorFocus, 'is-rail-hidden': railHidden }]" data-testid="feature-overview">
    <header class="ov-head" data-pl-part="page-head">
      <div class="ov-row">
      <FeatureStageRow
        :feature-id="l.id" :stage="l.stage"
        :external-ref="l.external_ref" :external-url="l.external_url"
        :live="l.stage_live" :synced-at="l.synced_at" :refreshing="refreshing"
        :open-defects="l.ship_check?.open_defects?.length || 0"
      >
        <template v-if="l.project_name" #project>
          <span class="ov-project" data-testid="overview-project">{{ l.project_name }}</span>
        </template>
      </FeatureStageRow>
      <Button
        v-if="canWrite && l.stage_live"
        variant="ghost" size="sm" class="ov-follow-up"
        data-testid="overview-new-follow-up"
        :aria-label="t('pipeline.feature_ledger_view.nav.new_follow_up_aria', { title: l.title })"
        @click="newFollowUp"
      >
        <Icon name="arrow-right" :size="12" />
        {{ t('pipeline.feature_ledger_view.nav.new_follow_up') }}
      </Button>
      </div>
      <FeatureTitle
        class="ov-title" data-pl-part="page-title"
        :feature-id="l.id" :title="l.title" :editable="canWrite && l.stage_live"
        @saved="setLedger"
      />
    </header>

    <FeatureSectionNav :entries="entries" end-id="overview-end">
      <span id="overview-outline" class="ov-outline"></span>
    </FeatureSectionNav>

    <div class="ov-grid">
      <div class="ov-main">
        <p v-if="summary" class="ov-summary" data-testid="overview-summary" data-pl-part="lead">{{ summary }}</p>

        <FeatureSpec
          :feature-id="l.id"
          :body="l.body"
          :images="images.items.value"
          :can-write="canWrite"
          :attach="attachToSpec"
          :detach="detachFromSpec"
          :tracked="!l.stage_live"
          :tracker="l.origin"
          :external-url="l.external_url"
          :project="l.project_id"
          :title="l.title"
          foldable
          outline-target="#overview-outline"
          @saved="setLedger"
        />

        <section class="ov-tasks" data-testid="overview-tasks">
          <h2 class="ov-kicker" data-pl-part="kicker">{{ t('pipeline.feature_ledger_view.section.tasks') }}</h2>
          <p v-if="!tasks" class="ov-empty">{{ t('common.status.loading') }}</p>
          <p v-else-if="!tasks.length" class="ov-empty" data-testid="overview-tasks-empty">
            {{ t('pipeline.feature_ledger_view.overview.tasks_empty') }}
            <router-link :to="tasksLink" class="ov-link">{{ t('pipeline.feature_ledger_view.overview.tasks_empty_link') }}</router-link>
          </p>
          <ul v-else class="ov-task-list" data-pl-part="tasks">
            <li v-for="task in shownTasks" :key="task.id">
              <router-link
                :to="{ name: 'task-detail', params: { id: task.id } }"
                class="ov-task" data-testid="overview-task" data-pl-part="task-row" :data-task-id="task.id"
              >
                <span class="ov-task-status" :data-status="task.status">
                  <TaskStatusIcon :status="task.status" :size="13" />
                  <span aria-hidden="true">{{ statusLabel(task.status) }}</span>
                </span>
                <span class="ov-task-id" data-pl-part="task-id">#{{ task.id }}</span>
                <span class="ov-task-title">{{ task.title }}</span>
              </router-link>
            </li>
          </ul>
          <router-link
            v-if="hiddenTasks"
            :to="tasksLink" class="ov-link ov-tasks-all" data-testid="overview-tasks-all"
          >{{ t('pipeline.feature_ledger_view.overview.tasks_all', { n: tasks.length }) }}</router-link>
        </section>
      </div>

      <FeatureFactsMini v-if="railHidden" class="ov-rail ov-rail-mini" :tasks="tasks" @expand="railHidden = false" />
      <FeatureFacts v-else class="ov-rail" :tasks="tasks" collapsible @collapse="railHidden = true" />
    </div>
    <div id="overview-end" aria-hidden="true"></div>
  </div>
</template>

<style scoped>
/* Sizes, rules and faces follow `Feature Overview.dc.html`: an ink double
   rule over the section strip, a serif lead and title, a reading-size spec,
   the feature's tasks as plain rows, and a rail of facts whose figures are in
   the UI sans (see FeatureFacts). */
.ov { display: flex; flex-direction: column; margin-top: 0.75rem; }
.ov-head { display: flex; flex-direction: column; gap: 1.125rem; padding-top: 2rem; }
.ov-title {
    font-family: var(--font-display); font-weight: 400;
    font-size: clamp(30px, 3.6vw, 44px); line-height: 1.1; letter-spacing: -0.01em;
    text-wrap: balance; color: var(--color-fg);
}
.ov-project { font: inherit; }
.ov > :deep(.fsn) { margin-top: 2.5rem; border-top: 3px double var(--skin-ink); }
.ov > :deep(.fsn .fsn-list) { padding-block: 0.5rem; }
.ov-outline:empty { display: none; }
.ov-grid {
    display: grid; gap: 2.5rem 3rem; padding: 2rem 0 4rem;
    grid-template-columns: minmax(0, 1fr) minmax(16rem, 300px);
    align-items: start;
}
/* Stuck under the section strip (the strip's own height less the pane
   padding it covers), scrolling on its own when taller than the pane. */
.ov-rail {
    position: sticky; top: 3.25rem;
    max-height: calc(100dvh - 7rem); overflow-y: auto; overscroll-behavior: contain;
}
.ov.is-rail-hidden .ov-grid { grid-template-columns: minmax(0, 1fr) 3.5rem; column-gap: 1.5rem; }
.ov.is-rail-hidden .ov-main :deep(.fs-body) { max-width: none; }
@media (max-width: 1023px) {
    .ov-grid { grid-template-columns: minmax(0, 1fr); }
    .ov-rail { position: static; max-height: none; overflow: visible; }
    .ov.is-rail-hidden .ov-grid { grid-template-columns: minmax(0, 1fr); }
    .ov-rail-mini { display: none; }
}
.ov-main {
    display: flex; flex-direction: column; gap: 1.125rem; min-width: 0;
    font-size: 17px; line-height: 1.7; color: var(--color-slate-700);
}
.ov-summary {
    font-family: var(--font-display); font-size: 26px; line-height: 1.4;
    max-width: 24em; text-wrap: pretty; color: var(--color-fg);
    overflow-wrap: anywhere;
}
/* On the overview the spec is read, not managed: no card around it, and the
   body at the page's reading size. */
.ov-main :deep(.fs-card) {
    padding: 0; border: 0; border-radius: 0; background: none; box-shadow: none;
}
.ov-main :deep(.fs-body) {
    font-size: 17px; line-height: 1.7; color: var(--color-slate-700); max-width: 64ch;
}
.ov-main :deep(.fs-body.is-folded) { max-height: 26rem; }
/* The spec's own top heading repeats the page title above it. */
.ov-main :deep(.fs-body > h1:first-child) { display: none; }
.ov-main :deep(.fs-body h1), .ov-main :deep(.fs-body h2) {
    font-family: var(--font-display); font-weight: 400; font-size: 26px; line-height: 1.2;
    border: 0; padding: 0; margin: 1.75rem 0 0.5rem; color: var(--color-fg);
}
.ov-main :deep(.fs-body :is(h3, h4)) {
    font-size: 17px; font-weight: 600; margin: 1.25rem 0 0.25rem; color: var(--color-fg);
}
.ov-main :deep(.fs-body :is(p, ul, ol)) { margin-bottom: 1.125rem; }
.ov-main :deep(.fs-body :is(table, pre)) { font-size: 14px; line-height: 1.55; }
.ov-main :deep(.fs-body :not(pre) > code) { font-size: 0.85em; }
.ov-main :deep(.fs-more) {
    align-self: flex-start; height: auto; min-height: 0; padding: 0; margin-top: 0.25rem;
    background: none; box-shadow: none; border-radius: 0;
    font-size: 14px; font-weight: 600; color: var(--color-fg);
    border-bottom: 1px solid var(--color-border-strong);
}
.ov-main :deep(.fs-more:hover) { color: var(--color-blue-700); border-color: currentColor; background: none; }
.ov-main :deep(#feature-spec) { scroll-margin-top: 3.25rem; }
.ov-tasks { margin-top: 0.875rem; }
.ov-kicker {
    font-family: var(--font-mono); font-size: 12px; font-weight: 500;
    letter-spacing: 0.08em; text-transform: uppercase; color: var(--color-fg-muted);
}
.ov-row { display: flex; align-items: center; justify-content: space-between; gap: 0.75rem; flex-wrap: wrap; }
.ov-follow-up { flex: none; }
.ov-task-list {
    display: flex; flex-direction: column; margin-top: 0.75rem;
    border-bottom: 1px solid var(--color-border);
}
.ov-task {
    display: grid; grid-template-columns: 7.5rem max-content minmax(0, 1fr);
    align-items: baseline; column-gap: 0.75rem; padding: 0.5rem 0;
    border-top: 1px solid var(--color-border);
    font-size: 15px; line-height: 1.5; color: var(--color-fg); text-decoration: none;
}
.ov-task:hover { color: var(--color-blue-700); }
.ov-task:focus-visible { outline: 2px solid var(--color-blue-500); outline-offset: 2px; }
.ov-task-status {
    display: inline-flex; align-items: center; gap: 0.375rem; align-self: center;
    font-size: 12px; color: var(--color-fg-muted); white-space: nowrap;
}
.ov-task-id {
    font-family: var(--font-mono); font-size: 13px; color: var(--color-fg-subtle);
    font-variant-numeric: tabular-nums;
}
.ov-task-title { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.ov-link {
    font-size: 14px; font-weight: 600; color: var(--color-fg); text-decoration: none;
    border-bottom: 1px solid var(--color-border-strong);
}
.ov-link:hover { color: var(--color-blue-700); border-color: currentColor; }
.ov-tasks-all { display: inline-block; margin-top: 0.75rem; }
@media (max-width: 767px) {
    .ov-task { grid-template-columns: max-content max-content minmax(0, 1fr); }
    .ov-task-status > span { display: none; }
}
.ov-empty { margin-top: 0.75rem; font-size: 14px; color: var(--color-fg-muted); }
@media (max-width: 767px) {
    .ov-head { padding-top: 1rem; }
    .ov > :deep(.fsn) { margin-top: 1.5rem; }
    .ov-summary { font-size: 24px; }
    .ov-main, .ov-main :deep(.fs-body) { font-size: 16px; }
}
/* The spec editor's focus layout: the page is the spec, nothing else. */
.ov.is-editor-focus > :not(.ov-grid),
.ov.is-editor-focus .ov-main > :not(:has(.md-editor.is-focus)),
.ov.is-editor-focus .ov-grid > :not(.ov-main) { display: none; }
.ov.is-editor-focus .ov-grid { grid-template-columns: minmax(0, 1fr); padding-top: 0; }
</style>

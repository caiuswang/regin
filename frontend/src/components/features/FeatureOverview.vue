<script setup>
// The overview: what the feature is and where it stands.
//
// Intent first — the title, one sentence, the spec, what "done" means — and
// beside it what is owed next and three facts. Everything the feature is
// WORKED through (slices, tasks, branch, defects, sessions, related) is the
// workbench's; the strip links there without counts, because a count here
// would be a second copy of the one the workbench draws.
//
// No create buttons: report-a-defect stays on `c` and in the shell's action
// slot, and every other create sits in the workbench section it adds to.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import FeatureFacts from './FeatureFacts.vue'
import FeatureSectionNav from './FeatureSectionNav.vue'
import FeatureSpec from './FeatureSpec.vue'
import FeatureStageRow from './FeatureStageRow.vue'
import FeatureTitle from './FeatureTitle.vue'
import {
  DEFECTS_ANCHOR, SESSIONS_ANCHOR, SLICES_ANCHOR, SPEC_ANCHOR, TASKS_ANCHOR, reveal,
} from '../../utils/featureLinks'
import { acceptanceItems, specSummary } from './specParts.js'
import { useArrivalHash, useLedger } from './ledgerContext.js'

const {
  ledger, canWrite, refreshing, editorFocus, images, attachToSpec, detachFromSpec, setLedger,
} = useLedger()
const { t } = useI18n()
const l = computed(() => ledger.value)

const summary = computed(() => specSummary(l.value.body))
const acceptance = computed(() => acceptanceItems(l.value.body))

const ROMAN = [[10, 'x'], [9, 'ix'], [5, 'v'], [4, 'iv'], [1, 'i']]
function roman(n) {
  let out = ''
  for (const [v, s] of ROMAN) while (n >= v) { out += s; n -= v }
  return out
}

const ACCEPTANCE_ANCHOR = 'overview-acceptance'
const STATUS_ANCHOR = 'overview-status'

const entries = computed(() => {
  const wb = (key, anchor) => ({
    key: `wb-${key}`, label: t(`pipeline.feature_ledger_view.section.${key}`),
    to: { name: 'feature-workbench', params: { id: l.value.id }, hash: `#${anchor}` },
  })
  return [
    { key: 'spec', anchor: SPEC_ANCHOR, label: t('pipeline.feature_ledger_view.section.spec') },
    { key: 'acceptance', anchor: ACCEPTANCE_ANCHOR, label: t('pipeline.feature_ledger_view.section.acceptance') },
    { key: 'status', anchor: STATUS_ANCHOR, label: t('pipeline.feature_ledger_view.section.status') },
    { key: 'workbench', divider: true, label: t('pipeline.feature_ledger_view.view.workbench') },
    wb('tasks', TASKS_ANCHOR),
    wb('defects', DEFECTS_ANCHOR),
    wb('sessions', SESSIONS_ANCHOR),
    wb('slices', SLICES_ANCHOR),
  ]
})

useArrivalHash(ledger, [SPEC_ANCHOR, ACCEPTANCE_ANCHOR, STATUS_ANCHOR], reveal)
</script>

<template>
  <div :class="['ov', { 'is-editor-focus': editorFocus }]" data-testid="feature-overview">
    <header class="ov-head" data-pl-part="page-head">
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

        <section :id="ACCEPTANCE_ANCHOR" class="ov-acceptance" data-testid="overview-acceptance">
          <h2 class="ov-kicker" data-pl-part="kicker">{{ t('pipeline.feature_ledger_view.section.acceptance') }}</h2>
          <ol v-if="acceptance.length" class="ov-items" data-pl-part="acceptance">
            <li v-for="(item, i) in acceptance" :key="i" class="ov-item" data-pl-part="acceptance-item">
              <span class="ov-num" aria-hidden="true" data-pl-part="acceptance-num">{{ roman(i + 1) }}.</span><span>{{ item }}</span>
            </li>
          </ol>
          <p v-else class="ov-empty" data-testid="overview-acceptance-empty">
            {{ t('pipeline.feature_ledger_view.overview.acceptance_empty') }}
          </p>
        </section>
      </div>

      <FeatureFacts />
    </div>
    <div id="overview-end" aria-hidden="true"></div>
  </div>
</template>

<style scoped>
/* Sizes, rules and faces follow `Feature Overview.dc.html`: an ink double
   rule over the section strip, a serif lead and title, a reading-size spec,
   roman-numbered acceptance rows, and a rail of facts whose figures are in
   the UI sans (see FeatureFacts). */
.ov { display: flex; flex-direction: column; margin-top: 0.75rem; }
.ov-head { display: flex; flex-direction: column; gap: 1.125rem; padding-top: 2rem; }
.ov-title {
    font-family: var(--font-display); font-weight: 400;
    font-size: clamp(30px, 3.6vw, 44px); line-height: 1.1; letter-spacing: -0.01em;
    max-width: 28ch; text-wrap: balance; color: var(--color-fg);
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
@media (max-width: 1023px) {
    .ov-grid { grid-template-columns: minmax(0, 1fr); }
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
.ov-main :deep(#feature-spec), .ov-acceptance { scroll-margin-top: 3.25rem; }
.ov-acceptance { margin-top: 0.875rem; }
.ov-kicker {
    font-family: var(--font-mono); font-size: 12px; font-weight: 500;
    letter-spacing: 0.08em; text-transform: uppercase; color: var(--color-fg-muted);
}
/* One numeral column for all rows, as wide as the widest numeral. */
.ov-items {
    display: grid; grid-template-columns: minmax(40px, max-content) minmax(0, 1fr);
    column-gap: 0.75rem; margin-top: 1.125rem;
    border-bottom: 1px solid var(--color-border);
}
.ov-item {
    grid-column: 1 / -1; display: grid; grid-template-columns: subgrid;
    align-items: baseline; padding: 0.875rem 0; border-top: 1px solid var(--color-border);
    color: var(--color-slate-700); overflow-wrap: anywhere; text-wrap: pretty;
}
.ov-num {
    font-family: var(--font-display); font-style: italic; font-size: 24px; line-height: 1;
    white-space: nowrap; color: var(--color-fg-subtle);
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

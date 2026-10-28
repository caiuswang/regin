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
    <header class="ov-head">
      <FeatureStageRow
        :feature-id="l.id" :stage="l.stage"
        :external-ref="l.external_ref" :external-url="l.external_url"
        :live="l.stage_live" :synced-at="l.synced_at" :refreshing="refreshing"
      >
        <template v-if="l.project_name" #project>
          <span class="ov-project" data-testid="overview-project">{{ l.project_name }}</span>
        </template>
      </FeatureStageRow>
      <FeatureTitle
        class="ov-title"
        :feature-id="l.id" :title="l.title" :editable="canWrite && l.stage_live"
        @saved="setLedger"
      />
    </header>

    <FeatureSectionNav :entries="entries" end-id="overview-end">
      <span id="overview-outline" class="ov-outline"></span>
    </FeatureSectionNav>

    <div class="ov-grid">
      <div class="ov-main">
        <p v-if="summary" class="ov-summary" data-testid="overview-summary">{{ summary }}</p>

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

        <section :id="ACCEPTANCE_ANCHOR" class="card ov-acceptance" data-testid="overview-acceptance">
          <h2 class="card-header">{{ t('pipeline.feature_ledger_view.section.acceptance') }}</h2>
          <ol v-if="acceptance.length" class="ov-items">
            <li v-for="(item, i) in acceptance" :key="i" class="ov-item">{{ item }}</li>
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
.ov { display: flex; flex-direction: column; gap: 1rem; margin-top: 0.75rem; }
.ov-head { display: flex; flex-direction: column; gap: 0.4rem; }
.ov-title { font-size: 1.5rem; font-weight: 600; line-height: 1.25; color: var(--color-fg); }
.ov-project { font-size: 11.5px; color: var(--color-fg-subtle); }
.ov-outline:empty { display: none; }
.ov-grid {
    display: grid; gap: 1.5rem;
    grid-template-columns: minmax(0, 1fr) minmax(14rem, 18rem);
    align-items: start;
}
@media (max-width: 1023px) {
    .ov-grid { grid-template-columns: minmax(0, 1fr); }
}
.ov-main { display: flex; flex-direction: column; gap: 1rem; min-width: 0; }
.ov-summary {
    font-size: 1.0625rem; line-height: 1.5; color: var(--color-fg);
    overflow-wrap: anywhere;
}
.ov-main :deep(#feature-spec), .ov-acceptance { scroll-margin-top: 3.25rem; }
.ov-items { display: flex; flex-direction: column; margin-top: 0.5rem; counter-reset: ac; }
.ov-item {
    display: grid; grid-template-columns: 2rem minmax(0, 1fr); gap: 0.25rem;
    padding: 0.5rem 0; border-top: 1px solid var(--color-border);
    font-size: 0.8125rem; color: var(--color-fg); overflow-wrap: anywhere;
    counter-increment: ac;
}
.ov-item::before {
    content: counter(ac) "."; color: var(--color-fg-subtle);
    font-variant-numeric: tabular-nums;
}
.ov-empty { margin-top: 0.5rem; font-size: 11.5px; color: var(--color-fg-muted); }
/* The spec editor's focus layout: the page is the spec, nothing else. */
.ov.is-editor-focus > :not(.ov-grid),
.ov.is-editor-focus .ov-main > :not(:has(.md-editor.is-focus)),
.ov.is-editor-focus .ov-grid > :not(.ov-main) { display: none; }
.ov.is-editor-focus .ov-grid { grid-template-columns: minmax(0, 1fr); }
</style>

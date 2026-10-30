<script setup>
// The eyebrow over a feature's title, on both readings: where it stands
// (stage and round), what it is called by (`#id`, the tracker reference), and
// how fresh that standing is.
//
// Freshness rides BESIDE the stage, never inside it — it is a fact about a
// fetch, not about where the feature stands. A NATIVE feature's stage is
// derived from rows in this database and cannot lag, so it says `live` and
// nothing about when it was last read; a tracked one says when the tracker
// last answered, and keeps saying it while a refresh is in flight.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Badge from '../Badge.vue'
import PlSlot from '../pipeline/PlSlot.vue'
import { STAGE_COLOR, asOf } from '../../utils/ledgerFormat'
import { stageWord } from '../../utils/featureStages'

const props = defineProps({
  featureId: { type: Number, required: true },
  stage: { type: Object, required: true },
  externalRef: { type: String, default: null },
  externalUrl: { type: String, default: null },
  live: { type: Boolean, default: false },
  syncedAt: { type: String, default: null },
  refreshing: { type: Boolean, default: false },
  openDefects: { type: Number, default: 0 },
})
const { t } = useI18n()

const color = computed(() => STAGE_COLOR[props.stage?.stage] || 'gray')
const synced = computed(() => asOf(props.syncedAt))
// The done-claim's own time: rendered once a ship has written it, so a
// shipped feature says when it was claimed and not only that it was.
const claimed = computed(() => asOf(props.stage?.claimed_at))
</script>

<template>
  <div class="fsr" data-testid="feature-stage-row" data-pl-part="stage-row">
    <Badge :color="color" :label="stageWord(stage.stage, t)" data-pl-part="stage-tag" />
    <i18n-t keypath="misc.feature_stage_line.rounds" tag="span" class="fsr-meta" scope="global">
      <template #n><b>{{ stage.rounds }}</b></template>
    </i18n-t>
    <span v-if="claimed" class="fsr-meta" data-testid="feature-claimed-at">
      {{ t('misc.feature_stage_line.claimed', { time: claimed }) }}
    </span>
    <!-- The address `--feature <id>` takes, selectable on its own. -->
    <span class="fsr-id" data-testid="feature-id" data-pl-part="row-id">#{{ featureId }}</span>
    <slot name="project" />
    <a
      v-if="externalRef"
      class="fsr-ref focus-visible:outline-2 focus-visible:outline-blue-500"
      :href="externalUrl || undefined"
      target="_blank"
      rel="noopener"
      data-testid="stage-ref"
    >{{ externalRef }}</a>
    <span v-if="live" class="fsr-meta fsr-live" data-testid="stage-live" data-pl-part="stage-live">
      <span class="fsr-dot" aria-hidden="true"></span>{{ t('misc.feature_stage_line.live') }}
    </span>
    <span v-else-if="synced || refreshing" class="fsr-meta fsr-live" data-testid="stage-freshness">
      <span v-if="refreshing" class="fsr-spin" aria-hidden="true"></span>
      <template v-if="synced">{{ t('misc.feature_stage_line.as_of', { time: synced }) }}</template>
      <template v-if="refreshing">
        <template v-if="synced"> · </template>{{ t('misc.feature_stage_line.asking') }}
      </template>
    </span>
    <!-- The pixel theme's level track, where a feature's stage is a station
         on a line; every other theme draws nothing here. -->
    <PlSlot name="FeatureLevel" :stage="stage.stage" :open-defects="openDefects" />
  </div>
</template>

<style scoped>
.fsr {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem 0.75rem;
    min-width: 0;
}
.fsr-meta {
    font-size: 11.5px; color: var(--color-fg-subtle);
    font-variant-numeric: tabular-nums;
}
.fsr-meta b { color: var(--color-fg); }
.fsr-id {
    font-family: var(--font-mono, monospace); font-weight: 600;
    font-size: 0.8125rem; color: var(--color-fg-faint);
    font-variant-numeric: tabular-nums;
}
.fsr-ref {
    font-family: var(--font-mono, monospace); font-size: 11.5px;
    color: var(--color-fg-subtle); text-decoration: none;
    border-bottom: 1px dotted var(--color-border-strong);
}
.fsr-ref:hover { color: var(--color-fg); }
.fsr-live { display: inline-flex; align-items: center; gap: 0.3rem; }
.fsr-dot {
    width: 6px; height: 6px; border-radius: 999px;
    background: var(--color-green-500, #22c55e);
}
.fsr-spin {
    width: 10px; height: 10px; border-radius: 999px;
    border: 2px solid var(--color-slate-300);
    border-top-color: var(--color-blue-500);
    animation: fsr-spin 700ms linear infinite;
}
@keyframes fsr-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) {
    .fsr-spin { animation: none; }
}
</style>

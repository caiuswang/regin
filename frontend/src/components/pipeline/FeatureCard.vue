<script setup>
// One feature as a phone card (2c). An escaped card is bordered and lists the
// defects blamed on it.
import { useI18n } from 'vue-i18n'
import PlSlot from './PlSlot.vue'
import FeatureExpansion from './FeatureExpansion.vue'
import FeatureNextStep from '../features/FeatureNextStep.vue'
import FeatureFollowsChips from '../features/FeatureFollowsChips.vue'
import { AGO_COMPACT, fmtAgo } from '../../utils/time.js'
import { useJustCreated } from '../../composables/useJustCreated.js'
import ArchivedChip from '../features/ArchivedChip.vue'

defineProps({
  feature: { type: Object, required: true },
})

const justCreated = useJustCreated()
const { t } = useI18n()
</script>

<template>
  <article class="fc" :class="{ 'is-escaped': feature.stage === 'escaped' }" :data-testid="`feature-card-${feature.id}`" :data-just-created="justCreated === feature.id || undefined" data-pl-part="card" :data-stage="feature.stage">
    <header class="fc-head">
      <span class="fc-id" data-testid="feature-id" data-pl-part="row-id">#{{ feature.id }}</span>
      <router-link :to="`/features/${feature.id}`" class="fc-title focus-visible:outline-2 focus-visible:outline-blue-500">{{ feature.title }}</router-link>
      <ArchivedChip v-if="feature.archive_state === 'archived'" />
      <span class="fc-ago" data-pl-part="card-meta">{{ fmtAgo(feature.last_activity, AGO_COMPACT) }}</span>
      <slot name="actions" :row="feature" />
    </header>
    <div class="fc-line">
      <PlSlot name="StageTrack" :stage="feature.stage" compact />
      <span class="fc-fig">{{ t('pipeline.feature_card.tasks', { done: feature.tasks_done, total: feature.tasks }) }}</span>
      <span class="fc-fig" :class="{ 'is-warn': feature.defects.open }">{{ t('pipeline.feature_card.defects', { open: feature.defects.open, total: feature.defects.total }) }}</span>
    </div>
    <FeatureFollowsChips :ids="feature.follows || []" />
    <FeatureNextStep :step="feature.next_step" />
    <FeatureExpansion v-if="feature.stage === 'escaped' && feature.defects.open" :feature="feature" compact />
  </article>
</template>

<style scoped>
.fc {
    display: flex; flex-direction: column; gap: 0.5rem;
    border: 1px solid var(--color-border); border-radius: var(--radius-xl);
    background: var(--color-surface); padding: 0.8rem 0.9rem;
}
.fc.is-escaped { border-color: var(--color-amber-400); }
[data-theme="dark"] .fc { background: var(--color-slate-50); border-color: transparent; }
[data-theme="dark"] .fc.is-escaped { border-color: var(--color-amber-400); }
.fc-head { display: flex; align-items: baseline; gap: 0.45rem; min-width: 0; }
.fc-id { font-size: 12px; color: var(--color-fg-faint); flex: none; }
.fc-title {
    flex: 1; min-width: 0; font-size: 14.5px; font-weight: 700; color: var(--color-fg);
    text-decoration: none; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
    min-height: 24px;
}
.fc-ago { font-size: 12px; color: var(--color-fg-faint); flex: none; }
.fc-line { display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap; }
.fc-fig { font-size: 12.5px; color: var(--color-fg-muted); font-variant-numeric: tabular-nums; }
.fc-line .fc-fig:first-of-type { margin-left: auto; }
.fc-fig.is-warn { color: var(--color-warning-strong); font-weight: 600; }
</style>

<script setup>
// One STATS cell per feature row: tasks done, rounds · last activity, and the
// defect tally when any defect is blamed. Same fields and links as classic's
// four cells, so the testids carry over.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { AGO_COMPACT, fmtAgo } from '../../../../utils/time.js'
import { defectTally } from '../../../../utils/pipelineFormat.js'
import { defectsLink, tasksLink } from '../../../../utils/featureLinks'

const props = defineProps({
  row: { type: Object, required: true },
})

const { t } = useI18n()

const rounds = computed(() => {
  const n = Math.max(0, props.row.rounds || 0)
  return t('pipeline.pixel_feature_stats.rounds', { n }, n)
})
</script>

<template>
  <span role="cell" data-pl-part="stats">
    <span data-pl-part="stat-line">
      <span data-pl-part="stat-mark" aria-hidden="true">◎</span>
      <router-link
        v-if="row.tasks"
        :to="tasksLink(row.id)"
        data-pl-part="stat-link"
        :data-testid="`feature-tasks-link-${row.id}`"
      >{{ t('pipeline.pixel_feature_stats.tasks', { done: row.tasks_done, total: row.tasks }) }}</router-link>
      <span v-else>{{ t('pipeline.pixel_feature_stats.tasks', { done: 0, total: 0 }) }}</span>
    </span>
    <span data-pl-part="stat-line" data-testid="feature-rounds" :aria-label="t('pipeline.pixel_feature_stats.rounds_aria', { n: row.rounds })">
      <span data-pl-part="stat-mark" aria-hidden="true">↻</span><span data-pl-part="stat-text"><span>{{ rounds }} ·</span> <span>{{ fmtAgo(row.last_activity, AGO_COMPACT) }}</span></span>
    </span>
    <span v-if="row.defects.total" data-pl-part="stat-line" :data-warn="row.defects.open ? '' : undefined">
      <span data-pl-part="stat-mark" aria-hidden="true">✱</span>
      <router-link
        :to="defectsLink(row.id)"
        data-pl-part="stat-link"
        :data-testid="`feature-defects-link-${row.id}`"
      >{{ defectTally(row.defects) }}</router-link>
    </span>
  </span>
</template>

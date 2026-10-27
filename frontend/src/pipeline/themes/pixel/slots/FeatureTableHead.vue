<script setup>
// The pixel Features table reads FEATURE · LEVEL · STATS: the level track is
// the stage column, and tasks, rounds, activity and defects stack in one cell.
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
</script>

<template>
  <span role="columnheader" data-pl-part="level-head">{{ t('pipeline.pixel_feature_table_head.level') }}</span>
  <span role="columnheader" data-pl-part="stats-head">{{ t('pipeline.pixel_feature_table_head.stats') }}</span>
</template>

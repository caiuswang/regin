<script setup>
// Pixel head of the All-defects list: a ◀ FEATURES key back to the tab
// it lights and the server's match count. Classic has no head —
// its count is the toolbar's.
import { useI18n } from 'vue-i18n'

defineProps({
  total: { type: Number, default: null },
  backTo: { type: [String, Object], default: '/features' },
})
const { t } = useI18n()
</script>

<template>
  <div data-pl-part="panel-head" data-testid="defects-head">
    <router-link :to="backTo" data-pl-part="panel-link" data-pl-back="" data-testid="defects-back">{{ t('pipeline.pixel_defects_head.back') }}</router-link>
    <h2 data-pl-part="panel-title">{{ t('pipeline.pixel_defects_head.title') }}</h2>
    <span data-pl-part="panel-meta">{{ t('pipeline.pixel_defects_head.sub') }}</span>
    <span
      v-if="total != null"
      data-pl-part="panel-meta"
      data-pl-end=""
      data-testid="defects-head-count"
    >{{ t('pipeline.pixel_defects_head.count', { n: total }, total) }}</span>
  </div>
</template>

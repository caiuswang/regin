<script setup>
import { useContent } from '../../i18n/content.js'
import WorldMap from './WorldMap.vue'
import DocCard from './DocCard.vue'
import PrevNext from './PrevNext.vue'
import { provideDocSections } from './sections.js'

defineProps({
  page: { type: Object, default: null },
  path: { type: String, required: true },
})

const sections = provideDocSections()
const content = useContent()
</script>

<template>
  <div class="docs-wrap">
    <WorldMap :current="page?.path" :section="path" />
    <div class="docs-main">
      <DocCard
        v-if="page" :key="page.path"
        :level="content.docs.levelLabel(page)" :hud="page.hud" :title="page.title" :lead="page.lead" :sections="sections"
      />
      <div class="docs-content">
        <slot />
      </div>
      <PrevNext v-if="page" :page="page" />
    </div>
  </div>
</template>

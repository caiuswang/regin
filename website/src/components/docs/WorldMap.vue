<script setup>
import { computed } from 'vue'
import { useContent } from '../../i18n/content.js'
import { useLocalePath, useUi } from '../../i18n/locale.js'

const props = defineProps({
  current: { type: String, default: null },
  section: { type: String, default: '' },
})

const content = useContent()
const lp = useLocalePath()
const ui = useUi()
const groups = computed(() => content.value.docs.worldMap(props.section))
</script>

<template>
  <aside class="world-map" :aria-label="ui.worldMapAria">
    <div class="world-map-title">{{ ui.worldMap }}</div>
    <div v-for="group in groups" :key="group.label" class="world-map-group">
      <div class="world-map-label">{{ group.label }}</div>
      <RouterLink
        v-for="page in group.pages" :key="page.path" :to="lp(page.path)"
        class="world-map-entry" :class="{ 'is-sub': page.parent }"
        :aria-current="page.path === current ? 'page' : undefined"
      >
        <span class="world-map-code">{{ page.code }}</span>
        <span class="world-map-name">{{ page.title }}</span>
      </RouterLink>
    </div>
  </aside>
</template>

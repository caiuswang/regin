<script setup>
import { computed } from 'vue'
import { useContent } from '../../i18n/content.js'
import { useLocalePath, useUi } from '../../i18n/locale.js'

const props = defineProps({
  page: { type: Object, required: true },
})

const content = useContent()
const lp = useLocalePath()
const ui = useUi()
const around = computed(() => content.value.docs.neighbours(props.page))
</script>

<template>
  <nav class="prev-next" :aria-label="ui.prevNextAria">
    <RouterLink v-if="around.prev" :to="lp(around.prev.path)" class="prev-next-card is-prev">
      <span class="prev-next-kicker">{{ ui.prev }} · {{ around.prev.code }}</span>
      <span class="prev-next-title">{{ around.prev.title }}</span>
    </RouterLink>
    <RouterLink v-if="around.next" :to="lp(around.next.path)" class="prev-next-card is-next">
      <span class="prev-next-kicker">{{ ui.next }} · {{ around.next.code }} ▶</span>
      <span class="prev-next-title">{{ around.next.title }}</span>
    </RouterLink>
  </nav>
</template>

<script setup>
import { computed } from 'vue'
import { segments } from '../blocks/inline.js'
import { useLocalePath } from '../../i18n/locale.js'

// The Pipeline page's prose keeps its own bare <b>/<code>/<em> (styled by
// .pl-p), unlike InlineText's classed spans.
const props = defineProps({
  text: { type: String, required: true },
})

const lp = useLocalePath()
const segs = computed(() => segments(props.text))
</script>

<template>
  <template v-for="(seg, i) in segs" :key="i">
    <code v-if="seg.kind === 'code'">{{ seg.t }}</code>
    <b v-else-if="seg.kind === 'bold'">{{ seg.t }}</b>
    <em v-else-if="seg.kind === 'em'">{{ seg.t }}</em>
    <RouterLink v-else-if="seg.kind === 'link'" :to="lp(seg.href)">{{ seg.t }}</RouterLink>
    <template v-else>{{ seg.t }}</template>
  </template>
</template>

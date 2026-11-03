<script setup>
import { computed } from 'vue'
import { useContent } from '../../i18n/content.js'

const content = useContent()
const LEDGER = computed(() => content.value.pipeline.LEDGER)
</script>

<!-- One line per template line would leak indentation into the <pre>. -->
<template>
  <pre class="block-code"><template v-for="(line, i) in LEDGER" :key="i"><span v-if="line.prompt" class="pl-prompt">$ </span><span :class="{ 'pl-ok': line.ok }">{{ line.t }}</span>{{ i < LEDGER.length - 1 ? '\n' : '' }}</template></pre>
</template>

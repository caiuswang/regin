<script setup>
import { useContent } from '../../i18n/content.js'

const content = useContent()
</script>

<template>
  <div class="pl-facts">
    <div v-for="[fact, value] in content.pipeline.FACTS" :key="fact" class="pl-fact">
      <span class="pl-fact-key">{{ fact }}</span>
      <span class="pl-fact-value">{{ value }}</span>
    </div>
  </div>
</template>

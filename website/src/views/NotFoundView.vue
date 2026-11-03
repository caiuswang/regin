<script setup>
import { useRoute } from 'vue-router'
import DocCard from '../components/docs/DocCard.vue'
import { fill, useLocalePath, useUi } from '../i18n/locale.js'

const route = useRoute()
const ui = useUi()
const lp = useLocalePath()
</script>

<template>
  <DocCard level="GAME OVER" hud="404" :title="ui.notFoundTitle" :lead="fill(ui.notFoundLead, { path: route.path })">
    <RouterLink :to="lp('/')" class="key-primary">{{ ui.continue }}</RouterLink>
  </DocCard>
</template>

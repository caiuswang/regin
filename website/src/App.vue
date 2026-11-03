<script setup>
import { computed } from 'vue'
import { useRoute } from 'vue-router'
import SiteHeader from './components/SiteHeader.vue'
import SiteFooter from './components/SiteFooter.vue'
import DocsShell from './components/docs/DocsShell.vue'
import { splitLocale, useUi } from './i18n/locale.js'

const route = useRoute()
const ui = useUi()
const isHome = computed(() => route.meta.home === true)
const sitePath = computed(() => splitLocale(route.path).path)
</script>

<template>
  <a href="#main" class="skip-link focus-visible:ring">{{ ui.skipLink }}</a>
  <SiteHeader :variant="isHome ? 'home' : 'docs'" />
  <main id="main">
    <RouterView v-if="isHome" />
    <DocsShell v-else :page="route.meta.page ?? null" :path="sitePath">
      <RouterView />
    </DocsShell>
  </main>
  <SiteFooter v-if="isHome" />
</template>

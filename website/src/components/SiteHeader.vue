<script setup>
import { useLocalePath, useUi } from '../i18n/locale.js'
import LocaleSwitch from './LocaleSwitch.vue'

defineProps({
  variant: { type: String, default: 'docs', validator: (v) => v === 'home' || v === 'docs' },
})

const lp = useLocalePath()
const ui = useUi()
</script>

<template>
  <header class="site-header">
    <div class="header-inner">
      <RouterLink :to="lp('/')" class="brand">
        <span class="logo-square" aria-hidden="true" />
        <span class="brand-name">regin</span>
        <span class="brand-badge">{{ variant === 'home' ? 'BETA' : 'DOCS' }}</span>
      </RouterLink>
      <nav class="header-nav" :aria-label="ui.mainNav">
        <RouterLink v-if="variant === 'home'" :to="lp('/getting-started')" class="header-link">{{ ui.guide }}</RouterLink>
        <RouterLink v-else :to="lp('/')" class="header-link">{{ ui.home }}</RouterLink>
        <LocaleSwitch />
        <a href="https://github.com/caiuswang/regin" class="key-outline focus-visible:ring">GITHUB</a>
      </nav>
    </div>
  </header>
</template>

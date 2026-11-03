<script setup>
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { localePath, splitLocale, useLocale, useUi, writePref } from '../i18n/locale.js'

const OPTIONS = [
  { locale: 'en', label: 'EN', lang: 'en' },
  { locale: 'zh-CN', label: '中文', lang: 'zh-CN' },
]

const route = useRoute()
const router = useRouter()
const locale = useLocale()
const ui = useUi()

const links = computed(() => {
  const { path } = splitLocale(route.path)
  return OPTIONS.map((o) => ({
    ...o,
    current: o.locale === locale.value,
    href: router.resolve({ path: localePath(o.locale, path), query: route.query, hash: route.hash }).href,
  }))
})

// A modified click (new tab/window) is left to the browser; it records no
// preference because the reader has not switched this tab.
function go(event, link) {
  if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
  event.preventDefault()
  writePref(link.locale)
  router.push(link.href)
}
</script>

<template>
  <span class="locale-switch" role="group" :aria-label="ui.language">
    <template v-for="link in links" :key="link.locale">
      <span v-if="link.current" class="locale-key is-current" :lang="link.lang" aria-current="true">{{ link.label }}</span>
      <a
        v-else :href="link.href" class="locale-key focus-visible:ring"
        :lang="link.lang" :hreflang="link.lang" @click="go($event, link)"
      >{{ link.label }}</a>
    </template>
  </span>
</template>

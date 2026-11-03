<script setup>
import DocSections from '../components/blocks/DocSections.vue'
import { useContent } from '../i18n/content.js'

const content = useContent()
</script>

<template>
  <DocSections :sections="content.pages.GETTING_STARTED" />
</template>

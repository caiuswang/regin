<script setup>
// `/x/<extension-id>/<key>`: an extension's page surface — or the page a nav
// link or pipeline tab of the same key links to — inside the app shell.
import { computed, onBeforeUnmount, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import ExtensionSurface from '../components/workbench/ExtensionSurface.vue'
import { storedScope } from '../composables/usePipelineScope.js'
import { setPageProject, useExtensionSurface } from '../workbench/runtime.js'

const { t } = useI18n()
const route = useRoute()
// The project the link carried, else the one the operator last picked.
const scope = computed(() => route.query.project ?? storedScope())
watch(scope, setPageProject, { immediate: true })
onBeforeUnmount(() => setPageProject(null))
const id = computed(() => `${route.params.ext}.${route.params.key}`)
const surface = useExtensionSurface(id, scope)
</script>

<template>
  <div data-testid="extension-page">
    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ route.params.ext }}</div>
        <h1 class="page-title">{{ surface.title }}</h1>
      </div>
    </header>
    <p v-if="surface.status === 'safe'" class="ext-page-note" role="status">
      {{ t('shell.extension_runtime.page_safe', { id: route.params.ext }) }}
    </p>
    <p v-else-if="surface.status === 'absent'" class="ext-page-note" role="status">
      {{ t('shell.extension_runtime.page_missing', { id: route.params.ext, key: route.params.key }) }}
    </p>
    <ExtensionSurface v-else :id="id" :project="scope" />
  </div>
</template>

<style scoped>
.ext-page-note { font-size: 13px; color: var(--color-fg-muted); }
</style>

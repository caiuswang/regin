<script setup>
// /files — the full-page viewer. Every piece of state is read from the URL
// (the source, the view mode and diff layout from the query, the line anchor
// from the hash), so a reload or a pasted link reproduces the view (I8). The
// left pane is the file browser's slot (D11b): present in the layout, empty
// and collapsed until that feature fills it.
import { computed } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import FileViewer from '../components/files/FileViewer.vue'
import { sourceFromQuery, viewFromQuery } from '../components/files/source'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()
const source = computed(() => sourceFromQuery(route.query))
const state = computed(() => viewFromQuery(route.query))
const anchor = computed(() => route.hash || '')

// A different file is a new history entry, so back/forward and a reload
// follow it; a view, layout or anchor change rewrites the current one.
function navigate(next, nextAnchor) {
  router.push({ path: '/files', query: next, hash: nextAnchor || '' })
}

function replaceQuery(key, value) {
  const query = { ...route.query }
  if (value) query[key] = value
  else delete query[key]
  if (key === 'view' && value !== 'diff') delete query.layout
  router.replace({ query, hash: route.hash })
}

function setAnchor(next) {
  router.replace({ query: route.query, hash: next || '' })
}
</script>

<template>
  <div class="files-page" data-testid="files-page">
    <aside class="files-tree" data-testid="files-tree-pane" data-collapsed="true"
           :aria-label="t('misc.files_view.tree_aria')" hidden />
    <div class="files-main">
      <FileViewer
        v-if="source"
        :source="source"
        :anchor="anchor"
        :view="state.view"
        :layout="state.layout"
        @navigate="navigate"
        @update:view="replaceQuery('view', $event)"
        @update:layout="replaceQuery('layout', $event)"
        @update:anchor="setAnchor"
      />
      <p v-else class="files-empty" data-testid="files-empty">
        {{ t('misc.files_view.empty') }}
      </p>
    </div>
  </div>
</template>

<style scoped>
.files-page {
  display: flex;
  margin: 1rem;
  min-height: 0;
  border: 1px solid var(--color-border);
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--color-surface);
}
.files-tree { width: 0; flex-shrink: 0; }
.files-main { flex: 1; min-width: 0; min-height: 0; display: flex; flex-direction: column; }
.files-empty { padding: 1.5rem; font-size: 13px; color: var(--color-fg-muted); }
</style>

<script setup>
// The side-drawer mount of the same FileViewer the /files page uses (D8).
// Its state is the shared `useFilePreview` store; "Open page" hands the same
// source to /files, where it becomes URL-addressed.
import { computed, onBeforeUnmount, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { FocusScope } from 'reka-ui'
import Button from '../ui/Button.vue'
import FileViewer from './FileViewer.vue'
import { useFilePreview } from '../../composables/useFilePreview'
import { filesPageHref } from './source'
import api from '../../api'

const { t } = useI18n()
const { open, source, anchor, view, layout, openFilePreview, closeFilePreview } = useFilePreview()
const viewerSource = shallowRef(null)
const confirmation = ref(null)
const pending = ref(false)
const error = ref('')
let controller

const endpoint = '/files/conversation-preview'
const errorKeys = {
  forbidden: 'denied', 403: 'denied', missing: 'missing', 404: 'missing',
  unknown_cwd: 'unknown_cwd', target_changed: 'target_changed', bad_source: 'bad_source',
}

watch([open, source], async ([isOpen, target], _previous, onCleanup) => {
  viewerSource.value = null
  confirmation.value = null
  pending.value = false
  error.value = ''
  if (!isOpen || !target) return
  if (!target.conversation) {
    viewerSource.value = target
    return
  }
  if (target.error) {
    error.value = target.error
    return
  }
  const requestController = new AbortController()
  controller = requestController
  const { signal } = requestController
  onCleanup(() => requestController.abort())
  pending.value = true
  try {
    const result = await api.post(endpoint, { session: target.session, path: target.path }, { signal })
    if (signal.aborted) return
    if (result.ok === false) error.value = errorKeys[result.msg] || errorKeys[result.status] || 'failed'
    else if (result.confirmation) confirmation.value = result
    else viewerSource.value = { session: target.session, path: result.path }
  } catch {
    if (!signal.aborted) error.value = 'failed'
  } finally {
    if (!signal.aborted) pending.value = false
  }
}, { immediate: true })

async function confirm() {
  const choice = confirmation.value
  if (!choice) return
  const target = source.value
  const { signal } = controller
  pending.value = true
  confirmation.value = null
  try {
    const result = await api.post(endpoint, { session: target.session, confirmation: choice.confirmation }, {
      signal,
      response: async (res) => ({
        meta: JSON.parse(res.headers.get('X-File-Preview')),
        blob: await res.blob(),
      }),
    })
    if (signal.aborted) return
    if (result.ok === false) {
      error.value = errorKeys[result.msg] || errorKeys[result.status] || 'failed'
      return
    }
    const path = choice.path
    if (anchor.value) view.value = 'source'
    viewerSource.value = { session: target.session, path, preview: {
      blob: result.blob.slice(0, result.blob.size, result.meta.mime),
      meta: { ...result.meta, abs_path: path, name: path.split('/').pop(), first_line: 1 },
    } }
  } catch {
    if (!signal.aborted) error.value = 'failed'
  } finally {
    if (!signal.aborted) pending.value = false
  }
}

const pageHref = computed(() => filesPageHref(viewerSource.value, { view: view.value, layout: layout.value }, anchor.value))

// Escape inside the editor belongs to Monaco (find widget, read-only notice).
function onKey(event) {
  if (event.key !== 'Escape') return
  if (event.target instanceof Element && event.target.closest('.monaco-editor')) return
  closeFilePreview()
}
watch(open, (isOpen) => {
  if (isOpen) window.addEventListener('keydown', onKey)
  else window.removeEventListener('keydown', onKey)
}, { immediate: true })
onBeforeUnmount(() => window.removeEventListener('keydown', onKey))
</script>

<template>
  <Teleport to="body">
    <div v-if="open && source" class="fpd-backdrop">
      <Button variant="ghost" class="fpd-scrim" :aria-label="t('misc.file_preview_drawer.close_aria')" @click="closeFilePreview" />
      <!-- A trapped FocusScope joins Reka's scope stack, so a drawer opened
           from the presentation reader pauses the reader's trap and hands it
           back on close; a plain element would have its focus yanked back. -->
      <FocusScope as="aside" trapped class="fpd" role="dialog" aria-modal="true"
                  :aria-label="t('misc.file_preview_drawer.aria')" data-testid="file-preview-drawer" data-file-preview>
        <FileViewer
          v-if="viewerSource"
          v-model:view="view"
          v-model:layout="layout"
          v-model:anchor="anchor"
          :source="viewerSource"
          @navigate="openFilePreview"
        >
          <template #actions>
            <router-link v-if="!viewerSource.preview" :to="pageHref" class="fpd-link" data-testid="file-preview-open-page"
                         @click="closeFilePreview">{{ t('misc.file_preview_drawer.open_page') }}</router-link>
            <Button variant="ghost" size="sm" :aria-label="t('common.actions.close')" data-testid="file-preview-close"
                    @click="closeFilePreview">✕</Button>
          </template>
        </FileViewer>
        <div v-else class="fpd-prompt">
          <div class="fpd-prompt-heading">
            <h2>{{ t('misc.file_preview_drawer.aria') }}</h2>
            <Button variant="ghost" size="sm" :aria-label="t('common.actions.close')"
                    data-testid="file-preview-close" @click="closeFilePreview">✕</Button>
          </div>
          <p v-if="pending" role="status">{{ t('common.status.loading') }}</p>
          <p v-else-if="error" role="alert">{{ t(`misc.file_viewer.${error}`) }}</p>
          <template v-else-if="confirmation">
            <p>{{ t('misc.file_preview_drawer.confirm_external') }}</p>
            <code class="fpd-path" data-testid="external-preview-path">{{ confirmation.path }}</code>
            <div class="fpd-controls">
              <Button variant="secondary" @click="closeFilePreview">{{ t('common.actions.cancel') }}</Button>
              <Button variant="primary" data-testid="external-preview-confirm"
                      @click="confirm">{{ t('misc.file_preview_drawer.confirm_open') }}</Button>
            </div>
          </template>
        </div>
      </FocusScope>
    </div>
  </Teleport>
</template>

<style scoped>
.fpd-backdrop {
  position: fixed;
  inset: 0;
  z-index: var(--z-modal, 50);
  background: rgba(var(--scrim-rgb), 0.35);
  /* A Reka dialog underneath parks `pointer-events: none` on <body>. */
  pointer-events: auto;
  display: flex;
  justify-content: flex-end;
}
.fpd-backdrop .fpd-scrim {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  border-radius: 0;
  background: transparent;
}
.fpd {
  position: relative;
  width: min(56rem, 100vw);
  height: 100%;
  display: flex;
  flex-direction: column;
  background: var(--color-surface);
  border-left: 1px solid var(--color-border);
  box-shadow: var(--ds-shadow-lg);
}
.fpd-link { font-size: 12px; color: var(--color-link, var(--color-fg)); }
.fpd-prompt { display: grid; gap: 0.75rem; padding: 1.25rem; }
.fpd-prompt-heading, .fpd-controls { display: flex; align-items: center; gap: 0.5rem; }
.fpd-prompt-heading { justify-content: space-between; font-weight: 600; }
.fpd-controls { justify-content: flex-end; }
.fpd-path { overflow-wrap: anywhere; }
</style>

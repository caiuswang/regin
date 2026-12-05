<script setup>
// The image a Read returned, painted in place: seeing it costs no click, and
// clicking it opens the file drawer for zoom and download.
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { openFilePreview } from '../../composables/useFilePreview.js'
import Button from '../ui/Button.vue'
import { rawUrl, readImageSource } from './source.js'

const props = defineProps({
  span: { type: Object, required: true },
  maxHeight: { type: Number, default: 240 },
})

const { t } = useI18n()
const root = ref(null)
const url = ref('')
const error = ref('')

const source = computed(() => readImageSource(props.span))
const name = computed(() => {
  const path = props.span.attributes?.file_path
  return typeof path === 'string' && path ? path.split('/').pop() : props.span.span_id
})

// Reserved up front from the recorded size: a session can hold a hundred of
// these, and each one growing on load would shove the feed under the reader.
const boxStyle = computed(() => {
  const d = props.span.attributes?.image_dimensions
  const w = d?.displayWidth || d?.originalWidth
  const h = d?.displayHeight || d?.originalHeight
  if (!w || !h) return { maxHeight: `${props.maxHeight}px` }
  return {
    width: `min(100%, ${Math.min(w, Math.round(props.maxHeight * w / h))}px)`,
    aspectRatio: `${w} / ${h}`,
  }
})

function failureText(err) {
  if (err?.status === 404) return t('sessions.read_image.missing')
  if (err?.status === 403) return t('sessions.read_image.forbidden')
  return err?.message || t('sessions.read_image.failed')
}

let disposed = false
let requested = ''

async function load() {
  const target = source.value
  if (!target) return
  const key = rawUrl(target)
  requested = key
  error.value = ''
  try {
    const blobUrl = await api.getBlobUrl(key)
    if (disposed || requested !== key) {
      URL.revokeObjectURL(blobUrl)
      return
    }
    url.value = blobUrl
  } catch (err) {
    if (!disposed && requested === key) error.value = failureText(err)
  }
}

function release() {
  if (url.value) URL.revokeObjectURL(url.value)
  url.value = ''
}

function retry() {
  release()
  load()
}

function onDecodeError() {
  release()
  error.value = t('sessions.read_image.undecodable')
}

// Fetched as it nears the viewport: mounting a long session must not pull every
// screenshot in it at once. `scrollMargin`, not `rootMargin`: the feed scrolls in
// a nested container, and rootMargin only grows the viewport itself.
let observer = null
function stopObserving() {
  observer?.disconnect()
  observer = null
}

function loadWhenVisible() {
  stopObserving()
  observer = new IntersectionObserver((entries) => {
    if (!entries.some(entry => entry.isIntersecting)) return
    stopObserving()
    load()
  }, { scrollMargin: '600px' })
  observer.observe(root.value)
}

onMounted(loadWhenVisible)

// One reader instance steps from span to span.
watch(() => source.value && rawUrl(source.value), () => {
  release()
  error.value = ''
  requested = ''
  if (root.value) loadWhenVisible()
})

onBeforeUnmount(() => {
  disposed = true
  stopObserving()
  release()
})
</script>

<template>
  <div ref="root" class="rip" data-testid="read-image">
    <p v-if="error" class="rip-failure" role="alert" data-testid="read-image-error">
      <span class="rip-name">{{ name }}</span>
      <span>{{ error }}</span>
      <Button variant="link" size="sm" @click.stop="retry">{{ t('common.actions.retry') }}</Button>
    </p>
    <Button
      v-else
      variant="ghost"
      class="rip-thumb h-auto p-0"
      :style="boxStyle"
      :aria-label="t('sessions.read_image.open_aria', { name })"
      :title="name"
      data-testid="read-image-open"
      @click.stop="openFilePreview(source)"
    >
      <img
        v-if="url"
        :src="url"
        :alt="name"
        class="rip-img"
        data-testid="read-image-img"
        @error="onDecodeError"
      >
      <span v-else class="rip-pending" role="status">{{ t('common.status.loading') }}</span>
    </Button>
  </div>
</template>

<style scoped>
.rip { min-width: 0; max-width: 100%; }
.rip-thumb {
  display: block; max-width: 100%; min-height: 48px; overflow: hidden;
  border: 1px solid var(--color-border); border-radius: 8px;
  background: var(--color-surface-2); cursor: zoom-in;
}
.rip-thumb:hover { border-color: var(--color-border-strong); }
.rip-img { display: block; width: 100%; height: 100%; object-fit: contain; }
.rip-pending {
  display: block; padding: 14px 16px; font-size: 11.5px; color: var(--color-fg-faint);
}
.rip-failure {
  display: flex; flex-wrap: wrap; align-items: center; gap: 8px; margin: 0;
  font-size: 11.5px; color: var(--color-fg-muted);
}
.rip-name { min-width: 0; font-family: var(--font-mono); overflow-wrap: anywhere; }
</style>

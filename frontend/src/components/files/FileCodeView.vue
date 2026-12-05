<script setup>
// Source view: Monaco, read-only (D1). Monaco is imported here, on mount, and
// nowhere else, so no other route pays for it (I4). Line numbers follow the
// file, not the buffer: a Read span's content starts at its offset, so the
// gutter and the `#L` anchor both count from `meta.first_line`.
import { onBeforeUnmount, onMounted, ref, shallowRef, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { useTheme } from '../../composables/useTheme'
import { rawUrl } from './source'
import { monacoTheme } from './render'
import { lineHighlighter, onUserSelection } from './editorLines'
import { loadMonaco } from './loadMonaco'
import EditorLoadNotice from './EditorLoadNotice.vue'

const props = defineProps({
  meta: { type: Object, required: true },
  source: { type: Object, required: true },
  lines: { type: Object, default: null },
})
const emit = defineEmits(['failed', 'select'])

const { t } = useI18n()
const host = ref(null)
const ready = ref(false)
const error = ref('')
// Set when the file was read but the editor was not: the bytes are still worth
// showing, and "could not read this file" would be untrue.
const plainText = ref(null)
const editor = shallowRef(null)
let highlight = null
let monacoApi = null
let disposed = false

const { theme } = useTheme()

onMounted(async () => {
  let text
  try {
    const [loaded, body] = await Promise.all([
      loadMonaco().catch(() => null),
      api.getText(rawUrl(props.source)),
    ])
    monacoApi = loaded
    text = body
  } catch (err) {
    error.value = err.message || t('misc.file_viewer.load_failed')
    emit('failed', error.value)
    return
  }
  if (!monacoApi) {
    plainText.value = text
    return
  }
  if (disposed || !host.value) return
  const firstLine = props.meta.first_line || 1
  editor.value = monacoApi.editor.create(host.value, {
    value: text,
    language: props.meta.language || 'plaintext',
    readOnly: true,
    domReadOnly: true,
    automaticLayout: true,
    scrollBeyondLastLine: false,
    renderWhitespace: 'selection',
    theme: monacoTheme(theme.value),
    lineNumbers: (n) => String(n + firstLine - 1),
    fontSize: 13,
  })
  highlight = lineHighlighter(monacoApi, editor.value, firstLine)
  onUserSelection(editor.value, firstLine, (lines) => emit('select', lines))
  highlight(props.lines)
  ready.value = true
})

watch(() => props.lines, (lines) => highlight?.(lines))
watch(theme, (t) => monacoApi?.editor.setTheme(monacoTheme(t)))

onBeforeUnmount(() => {
  disposed = true
  const ed = editor.value
  if (!ed) return
  ed.getModel()?.dispose()
  ed.dispose()
})
</script>

<template>
  <div class="fcv" data-testid="file-code-view" :data-ready="ready ? 'true' : 'false'"
       :data-language="meta.language || 'plaintext'">
    <template v-if="plainText !== null">
      <EditorLoadNotice />
      <pre class="fcv-plain" data-testid="file-code-plain">{{ plainText }}</pre>
    </template>
    <template v-else>
      <p v-if="error" class="fcv-error" role="alert">{{ error }}</p>
      <p v-else-if="!ready" class="fcv-note" role="status">{{ t('misc.file_code_view.loading') }}</p>
      <div ref="host" class="fcv-host" />
    </template>
  </div>
</template>

<style scoped>
.fcv {
  position: relative;
  flex: 1;
  min-height: 20rem;
  display: flex;
  flex-direction: column;
}
.fcv-host { flex: 1; min-height: 0; }
.fcv-plain {
  flex: 1; min-height: 0; margin: 0; padding: 0.75rem 1.25rem; overflow: auto;
  font-family: var(--font-mono); font-size: 13px; color: var(--color-fg);
}
.fcv-note, .fcv-error {
  position: absolute;
  inset: 0 auto auto 0;
  padding: 1rem 1.25rem;
  font-size: 13px;
  color: var(--color-fg-muted);
}
.fcv-error { color: var(--color-danger); }
</style>

<!-- NOT scoped: Monaco renders its own DOM, which carries no scoped data-v. -->
<style>
.fv-line-highlight { background: rgba(250, 204, 21, 0.18); }
.fv-line-highlight-gutter { background: rgb(234, 179, 8); width: 3px !important; margin-left: 3px; }
</style>

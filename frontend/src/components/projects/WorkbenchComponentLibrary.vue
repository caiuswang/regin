<script setup>
import { ref, watch } from 'vue'
import api from '../../api'
import Button from '../ui/Button.vue'
import Input from '../ui/Input.vue'
import { useConfirm } from '../../composables/useConfirm'
import { forgetExtensionListings } from '../../workbench/runtime'

const props = defineProps({
  projectId: { type: [Number, String], default: null }, busy: Boolean,
  refresh: { type: Function, default: async () => {} },
})
const emit = defineEmits(['working'])
const { confirm } = useConfirm()
const source = ref('')
const extensions = ref([])
const working = ref(false)
const error = ref('')
const scope = () => props.projectId == null ? '' : `?project=${props.projectId}`
let generation = 0
async function load() {
  const mine = ++generation
  try {
    const body = await api.get(`/extensions${scope()}`)
    if (mine === generation) extensions.value = body.extensions || []
  } catch (e) { if (mine === generation) error.value = e.message }
}
watch(() => props.projectId, load, { immediate: true })
async function change(request) {
  if (props.busy || working.value) return
  working.value = true
  emit('working', true)
  error.value = ''
  try {
    const result = await request()
    if (result?.ok === false) throw new Error(result.msg)
    forgetExtensionListings()
    await load()
    await props.refresh()
  } catch (e) { error.value = e.message }
  finally { working.value = false; emit('working', false) }
}
async function install() {
  const value = source.value.trim()
  if (!value) return
  if (!await confirm('Install extension?', 'Extension code has full access as the signed-in user. Install only source you trust. Installation copies the source into regin; enable it below to show its components.')) return
  await change(() => api.post('/extensions/install', { source: value }))
}
function enable(ext) {
  return change(() => api.post(`/extensions/${encodeURIComponent(ext.id)}/enable`, { project: props.projectId }))
}
async function trust(ext) {
  if (!await confirm('Trust extension code?', `Allow ${ext.name} (${ext.fingerprint}) to run with your account’s access?`)) return
  return change(() => api.post(`/extensions/${encodeURIComponent(ext.id)}/trust`, { fingerprint: ext.fingerprint }))
}
</script>

<template>
  <section class="pl-panel library" data-testid="wb-component-library" aria-labelledby="library-title">
    <header class="pl-panel__head"><h3 id="library-title" class="pl-panel__title">Add your own components</h3></header>
    <div class="library-body">
      <p>Build and install any compatible extension, then arrange its components in the workbench. You control the source.</p>
      <details>
        <summary>Build a component from source</summary>
        <p>Extensions receive regin’s Vue runtime, Button, Card, Icon, Input, Textarea, MarkdownContent, authenticated API and project storage. Declare components in <code>regin-extension.yaml</code> and register them in <code>activate(ctx)</code>.</p>
        <p><a href="https://github.com/caiuswang/regin/blob/master/docs/workbench-extensions.md" target="_blank" rel="noopener noreferrer">Extension authoring and build guide</a> · Source examples: <code>example/extensions/</code></p>
      </details>
      <form class="source-form" @submit.prevent="install">
        <label for="wb-extension-source">Extension folder on the server or Git URL</label>
        <Input id="wb-extension-source" v-model="source" :disabled="busy || working" placeholder="/path/to/my-extension or https://…/my-extension.git" data-testid="wb-extension-source" />
        <Button type="submit" :disabled="busy || working || !source.trim()" data-testid="wb-extension-install">Install source</Button>
      </form>
      <p v-if="busy">Save or discard layout changes before installing or enabling components.</p>
      <p v-if="error" role="alert">{{ error }}</p>
      <p v-if="!extensions.length">No extensions installed. Start from an example or build your own using the guide.</p>
      <ul class="extension-list">
        <li v-for="ext in extensions" :key="ext.path" :data-testid="`wb-library-${ext.id}`">
          <div><strong>{{ ext.name || ext.id }}</strong> · {{ ext.state }} · {{ ext.renders ? 'Enabled here' : 'Not active here' }}</div>
          <p v-if="ext.error" role="alert">{{ ext.error }}</p>
          <ul><li v-for="surface in ext.contributes?.surfaces || []" :key="surface.key">{{ surface.title }} · {{ surface.slot }}</li></ul>
          <div class="extension-actions" v-if="ext.state !== 'invalid'">
            <Button v-if="ext.state === 'discovered'" size="sm" :disabled="busy || working" @click="trust(ext)">Review and trust code</Button>
            <Button v-if="!ext.renders" size="sm" :disabled="busy || working" :data-testid="`wb-enable-${ext.id}`" @click="enable(ext)">Enable for this scope</Button>
          </div>
        </li>
      </ul>
    </div>
  </section>
</template>

<style scoped>
.library { min-width: 0; }
.library-body { display: grid; gap: 0.8rem; padding: 1rem; font-size: 13px; overflow-wrap: anywhere; }
.library-body p { margin: 0; line-height: 1.6; }
.library-body a { color: var(--color-primary); text-decoration: underline; }
.library-body summary { cursor: pointer; font-weight: 600; }
.library-body summary:focus-visible { outline: 2px solid var(--color-primary); outline-offset: 2px; }
.library-body details p { margin-top: 0.6rem; }
.source-form { display: grid; gap: 0.5rem; }
.source-form button { justify-self: start; }
.extension-list { list-style: none; padding: 0; margin: 0; display: grid; gap: 0.8rem; }
.extension-list > li { border-top: 1px solid var(--color-border-subtle); padding-top: 0.8rem; min-width: 0; }
.extension-list ul { padding-left: 1.2rem; margin: 0.5rem 0; }
.extension-actions { display: flex; flex-wrap: wrap; gap: 0.5rem; }
</style>

<script setup>
// One extension contribution in a slot. This component is the error boundary
// (R5): an entry that failed to load or activate, a surface it never
// provided, or a component that throws while rendering all become the same
// card in this surface's place — nothing around it is touched (I4).
import { computed, onErrorCaptured, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useExtensionSurface } from '../../workbench/runtime.js'

const props = defineProps({
  id: { type: String, required: true },
  feature: { type: Object, default: null },
  project: { type: [Number, String], default: null },
})
defineOptions({ inheritAttrs: false })
const { t } = useI18n()

const surface = useExtensionSurface(() => props.id, () => props.project)
const crashed = ref('')
watch(() => props.id, () => { crashed.value = '' })

onErrorCaptured((err) => {
  crashed.value = err?.message || String(err)
  console.warn(`[extension surface ${props.id}]`, err)
  return false
})

const failure = computed(() => crashed.value
  || (surface.value.status === 'failed' ? surface.value.error : ''))
</script>

<template>
  <div v-if="surface.status !== 'absent' && surface.status !== 'safe'" class="ext-surface" v-bind="$attrs" :data-contribution="id" data-testid="extension-surface">
    <div v-if="failure" class="ext-failed" role="alert" data-testid="extension-failed">
      {{ t('shell.extension_runtime.failed', { id: surface.extId, message: failure }) }}
    </div>
    <component :is="surface.component" v-else-if="surface.status === 'ready'" :project="project" :feature="feature" />
    <p v-else-if="surface.status === 'loading'" class="ext-loading">{{ t('shell.extension_runtime.loading', { title: surface.title }) }}</p>
  </div>
</template>

<style scoped>
.ext-surface { min-width: 0; }
.ext-failed {
  border: 1px solid var(--color-danger);
  border-radius: var(--radius-xl);
  padding: 0.9rem 1rem;
  font-size: 13px;
  color: var(--color-danger-strong);
  background: var(--color-danger-soft);
  overflow-wrap: anywhere;
}
.ext-loading { font-size: 12.5px; color: var(--color-fg-muted); }
</style>

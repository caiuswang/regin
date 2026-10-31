<script setup>
// The task-run prompt surfaces a run under this project renders, in the
// locale it resolves to — each links to its editor opened on that locale.
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import { promptLocaleLabel } from '../../composables/usePromptLocaleVersions'

const props = defineProps({
  projectId: { type: [String, Number], required: true },
  refreshKey: { type: Number, default: 0 },
})

const { t } = useI18n()
const locale = ref('')
const surfaces = ref([])
const error = ref('')
const loading = ref(true)

async function load() {
  const sentFor = props.projectId
  error.value = ''
  try {
    const body = await api.get(`/projects/${props.projectId}/task-prompts`)
    if (sentFor !== props.projectId) return
    locale.value = body.locale
    surfaces.value = body.surfaces || []
  } catch (e) {
    if (sentFor === props.projectId) error.value = e?.message || String(e)
  } finally {
    loading.value = false
  }
}

watch(() => [props.projectId, props.refreshKey], load, { immediate: true })

function editorLink(slug) {
  return { path: '/prompt-templates', query: { surface: slug, locale: locale.value } }
}
</script>

<template>
  <section class="pl-panel tp" data-pl-part="panel" data-testid="project-task-prompts" aria-labelledby="tp-title">
    <header class="pl-panel__head" data-pl-part="panel-head">
      <h2 id="tp-title" class="pl-panel__title" data-pl-part="panel-title">{{ t('pipeline.task_prompts_section.title') }}</h2>
      <span v-if="locale" class="pl-panel__sub" data-pl-part="panel-meta" data-testid="project-task-prompts-locale">
        {{ t('pipeline.task_prompts_section.locale', { lang: promptLocaleLabel(locale) }) }}
      </span>
    </header>
    <p v-if="error" class="pl-panel__empty tp-fail" role="alert">{{ error }}</p>
    <p v-else-if="loading" class="pl-panel__empty" data-pl-part="panel-empty">{{ t('common.status.loading') }}</p>
    <ul v-else class="tp-list">
      <li v-for="s in surfaces" :key="s.slug" class="tp-row" :data-testid="`project-task-prompt-${s.slug}`">
        <router-link :to="editorLink(s.slug)" class="tp-name">{{ s.label }}</router-link>
        <code class="tp-slug">{{ s.slug }}</code>
        <span
          class="tp-state" :class="{ 'tp-state--custom': s.customized }"
          data-testid="project-task-prompt-state"
        >{{ s.customized ? t('pipeline.task_prompts_section.customized') : t('pipeline.task_prompts_section.builtin') }}</span>
      </li>
    </ul>
  </section>
</template>

<style scoped>
.tp-list { margin: 0; padding: 0; list-style: none; }
.tp-row {
    display: flex; flex-wrap: wrap; align-items: baseline; gap: 0.25rem 0.75rem;
    padding: 0.45rem 1.1rem; border-top: 1px solid var(--color-border-subtle); font-size: 12.5px; min-width: 0;
}
.tp-name { min-width: 0; overflow-wrap: anywhere; color: var(--color-fg); }
.tp-name:hover { text-decoration: underline; }
.tp-slug { font-size: 11px; color: var(--color-fg-muted); min-width: 0; overflow-wrap: anywhere; }
.tp-state { margin-left: auto; font-size: 11px; color: var(--color-fg-muted); }
.tp-state--custom { color: var(--color-warning, var(--color-amber-700)); font-weight: 600; }
.tp-fail { color: var(--color-danger); }
</style>

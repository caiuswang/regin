<script setup>
import { computed, nextTick, onMounted, ref } from 'vue'
import { useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Badge from './Badge.vue'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import PromptCategoryBar from './PromptCategoryBar.vue'
import PromptSkeletonEditor from './PromptSkeletonEditor.vue'
import SurfaceAgentPicker from './SurfaceAgentPicker.vue'
import { useConfirm } from '../composables/useConfirm'
import { areaColor, areaLabel, rowArea, usePromptCategory } from '../composables/usePromptCategory'
import { BASE_PROMPT_LOCALE, promptLocaleLabel } from '../composables/usePromptLocaleVersions'

const { confirm } = useConfirm()
const route = useRoute()
const { t } = useI18n()

const skeletons = ref([])
const agents = ref([])
const defaultAgent = ref(null)
const loading = ref(true)
const error = ref('')
const busy = ref('')

const editingSlug = ref(null)
const editingLocale = ref('')
const saveError = ref('')

// Literal double-brace strings can't be written inline in a Vue template
// (the tokenizer reads the inner }} as an interpolation close), so build it here.
const VAR_SYNTAX = '{{variable}}'

// One flat, uniformly-tiled grid — NOT a separate grid per area. Grouping by
// area fragmented the grid so small groups (Grader: 2) left whole empty
// columns while large ones (Memory: 6) wrapped raggedly. Sorting by (area,
// label) keeps each category visually clustered while the grid stays dense at
// any width; the category chips narrow it instead of sectioning it.
const sortedSkeletons = computed(() =>
  [...skeletons.value].sort(
    (a, b) =>
      areaLabel(rowArea(a)).localeCompare(areaLabel(rowArea(b))) ||
      (a.label || '').localeCompare(b.label || ''),
  ),
)

const { chips, category, filtered: visibleSkeletons, reveal, total, showBar } =
  usePromptCategory(sortedSkeletons)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const [templates, agentList] = await Promise.all([
      api.get('/prompt-templates?kind=skeleton'),
      api.get('/agents'),
    ])
    skeletons.value = templates.templates || []
    agents.value = agentList.agents || []
    defaultAgent.value = agentList.default || null
  } catch (err) {
    error.value = err.message || String(err)
  } finally {
    loading.value = false
  }
}

async function onBindAgent(skeleton, agentId) {
  error.value = ''
  busy.value = 'bind'
  try {
    const result = await api.patch(`/prompt-templates/${skeleton.slug}`, { agent: agentId })
    if (!result.ok) {
      error.value = result.error || t('guidance.prompt_skeletons_panel.bind_failed')
      return
    }
    skeleton.agent = result.template?.agent ?? agentId
  } catch (err) {
    error.value = err.message || String(err)
  } finally {
    busy.value = ''
  }
}

function startEdit(skeleton) {
  // Toggle the inline editor open/closed under the clicked row.
  editingSlug.value = editingSlug.value === skeleton.slug ? null : skeleton.slug
  editingLocale.value = ''
  saveError.value = ''
  error.value = ''
}

function cancelEdit() {
  editingSlug.value = null
  editingLocale.value = ''
  saveError.value = ''
}

function localePayload(locale) {
  return locale && locale !== BASE_PROMPT_LOCALE ? { locale } : {}
}

async function onSave({ body, tags, locale }) {
  saveError.value = ''
  busy.value = 'save'
  try {
    const result = await api.patch(`/prompt-templates/${editingSlug.value}`,
      { body, tags, ...localePayload(locale) })
    if (!result.ok) {
      saveError.value = result.msg || result.error || t('guidance.prompt_skeletons_panel.save_failed')
      return
    }
    await load()
    cancelEdit()
  } catch (err) {
    saveError.value = err.message || String(err)
  } finally {
    busy.value = ''
  }
}

async function resetToDefault(skeleton, locale = BASE_PROMPT_LOCALE) {
  const ok = await confirm(
    t('guidance.prompt_skeletons_panel.reset_confirm_title'),
    t('guidance.prompt_skeletons_panel.reset_confirm_body_locale',
      { label: skeleton.label, locale: promptLocaleLabel(locale) }),
    true,
  )
  if (!ok) return
  busy.value = 'reset'
  try {
    const result = await api.post(`/prompt-templates/${skeleton.slug}/reset`, localePayload(locale))
    if (!result.ok) {
      error.value = result.msg || result.error || t('guidance.prompt_skeletons_panel.reset_failed')
      return
    }
    // load() replaces the skeleton object; the open editor watches skeleton.body
    // and picks up the restored default.
    await load()
  } catch (err) {
    error.value = err.message || String(err)
  } finally {
    busy.value = ''
  }
}

// Deep-link target: `/prompt-templates?surface=<slug>[&locale=<id>]` opens
// that skeleton's editor on that locale and scrolls it into view.
async function openFromRoute() {
  const want = route.query.surface
  const target = want && skeletons.value.find((s) => s.slug === want)
  if (!target) return
  await reveal(target)
  editingLocale.value = String(route.query.locale || '')
  editingSlug.value = want
  await nextTick()
  document.getElementById(`sk-${want}`)?.scrollIntoView({ block: 'center' })
}

onMounted(async () => {
  await load()
  await openFromRoute()
})
</script>

<template>
  <div v-if="loading && !skeletons.length" class="empty-state">{{ t('guidance.prompt_skeletons_panel.loading') }}</div>
  <div v-else>
    <i18n-t keypath="guidance.prompt_skeletons_panel.intro" tag="p" class="panel-intro" scope="global">
      <template #var><code>{{ VAR_SYNTAX }}</code></template>
      <template #reset><em>{{ t('common.actions.reset') }}</em></template>
    </i18n-t>

    <div v-if="error" class="alert alert-info">{{ error }}</div>

    <Card class="agents-card">
      <div class="agents-card-head">
        <h3 class="area-title">{{ t('guidance.prompt_skeletons_panel.agents') }}</h3>
        <span v-if="agents.length" class="agents-count">{{ t('guidance.prompt_skeletons_panel.configured', { n: agents.length }) }}</span>
      </div>
      <i18n-t v-if="!agents.length" keypath="guidance.prompt_skeletons_panel.agents_empty" tag="p" class="agents-empty" scope="global">
        <template #key><code>topic_proposal_external_agents</code></template>
        <template #file><code>settings.local.json</code></template>
      </i18n-t>
      <ul v-else class="agents-list">
        <li v-for="a in agents" :key="a.id">
          <span class="agent-id">{{ a.id }}</span>
          <Badge v-if="a.id === defaultAgent" color="gray" :label="t('guidance.prompt_skeletons_panel.default_badge')" />
          <code class="agent-cmd">{{ a.command }}</code>
        </li>
      </ul>
    </Card>

    <PromptCategoryBar v-if="showBar" v-model="category" :chips="chips" :total="total" />

    <div class="prompt-grid">
      <div
        v-for="s in visibleSkeletons"
        :id="`sk-${s.slug}`"
        :key="s.slug"
        class="prompt-card"
        :class="{ 'prompt-card-editing': editingSlug === s.slug }"
      >
        <div class="prompt-card-main">
          <div class="card-eyebrow">
            <Badge :color="areaColor(rowArea(s))" :label="areaLabel(rowArea(s))" />
            <Badge v-if="!s.builtin" color="gray" :label="t('guidance.prompt_skeletons_panel.custom_badge')" />
          </div>
          <div class="font-medium mt-1">{{ s.label }}</div>
          <div v-if="s.description" class="row-desc">{{ s.description }}</div>
          <div class="row-meta">
            <code class="row-slug">{{ s.slug }}</code>
            <span class="row-dot">·</span>
            <span>{{ t('guidance.prompt_skeletons_panel.variables_count', { n: (s.variables || []).length }) }}</span>
            <template v-if="(s.tags || []).length">
              <span class="row-dot">·</span>
              <span class="row-tags">
                <span v-for="tag in s.tags" :key="tag" class="row-tag">{{ tag }}</span>
              </span>
            </template>
          </div>
        </div>
        <div class="prompt-card-controls">
          <SurfaceAgentPicker
            :model-value="s.agent"
            :agents="agents"
            :default-agent="defaultAgent"
            :disabled="busy === 'bind'"
            @update:model-value="(v) => onBindAgent(s, v)"
          />
          <div class="action-btns">
            <Button variant="secondary" size="sm" @click="startEdit(s)">
              {{ editingSlug === s.slug ? t('common.actions.close') : t('common.actions.edit') }}
            </Button>
            <Button variant="secondary" size="sm" :disabled="busy === 'reset'" @click="resetToDefault(s)">
              {{ t('common.actions.reset') }}
            </Button>
          </div>
        </div>
        <PromptSkeletonEditor
          v-if="editingSlug === s.slug"
          :skeleton="s"
          :busy="busy"
          :save-error="saveError"
          :initial-locale="editingLocale"
          @save="onSave"
          @cancel="cancelEdit"
          @reset="(locale) => resetToDefault(s, locale)"
        />
      </div>
    </div>

    <i18n-t v-if="!skeletons.length" keypath="guidance.prompt_skeletons_panel.empty" tag="div" class="empty-state" scope="global">
      <template #init><code>regin init</code></template>
      <template #rebuild><code>regin rebuild</code></template>
    </i18n-t>
  </div>
</template>

<style scoped>
.panel-intro {
    font-size: 0.85rem;
    color: var(--color-slate-600);
    max-width: 52rem;
    margin-bottom: 1rem;
}
.area-title {
    font-size: 0.8rem;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: var(--color-slate-500);
    margin: 0;
}
.agents-card { margin-bottom: 1.5rem; }
.agents-card-head {
    display: flex;
    align-items: baseline;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 0.6rem;
}
.agents-count {
    font-size: 0.72rem;
    color: var(--color-slate-400);
    white-space: nowrap;
}
.agents-empty {
    font-size: 0.8rem;
    color: var(--color-slate-500);
    margin: 0;
}
.agents-list {
    list-style: none;
    margin: 0;
    padding: 0;
    display: grid;
    /* min(18rem, 100%) so the column shrinks below 18rem on a phone-width
       pane instead of forcing a hard 288px min that overflows sideways. */
    grid-template-columns: repeat(auto-fill, minmax(min(18rem, 100%), 1fr));
    gap: 0.1rem 1.25rem;
}
.agents-list li {
    display: flex;
    align-items: baseline;
    gap: 0.5rem;
    padding: 0.25rem 0;
    min-width: 0;
}
.agent-id { font-weight: 500; font-size: 0.82rem; }
.agent-cmd {
    color: var(--color-slate-500);
    font-size: 0.75rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.prompt-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(min(28rem, 100%), 1fr));
    gap: 0.75rem;
    align-items: start;
}
.prompt-card {
    display: flex;
    flex-direction: column;
    min-width: 0;
    background: var(--color-surface);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
    padding: 0.875rem 1rem;
    transition: border-color 150ms, box-shadow 150ms;
}
.prompt-card:hover { border-color: var(--color-border-strong); }
/* An open editor takes the full grid width so the body + live-preview
   two-pane layout has room; the accent rail mirrors .tbl-row-active. */
.prompt-card-editing {
    grid-column: 1 / -1;
    border-color: var(--color-blue-500);
    box-shadow: inset 3px 0 0 var(--color-blue-500);
}
.prompt-card-editing:hover { border-color: var(--color-blue-500); }
.prompt-card-main { flex: 1 1 auto; min-width: 0; }
.card-eyebrow {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    margin-bottom: 0.1rem;
}
.prompt-card-controls {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: space-between;
    gap: 0.75rem;
    margin-top: 0.85rem;
}
.prompt-card-controls :deep(.ds-select-wrap) { min-width: 9.5rem; }
.prompt-card-editing :deep(.skeleton-editor) {
    margin-top: 0.85rem;
    padding-top: 0.85rem;
    border-top: 1px solid var(--color-border);
}
.action-btns {
    display: inline-flex;
    gap: 0.25rem;
}
.row-desc {
    font-size: 0.75rem;
    color: var(--color-slate-600);
    margin-top: 0.2rem;
    max-width: 46rem;
    overflow-wrap: anywhere;
}
.row-meta {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    margin-top: 0.3rem;
    min-width: 0;
    font-size: 0.72rem;
    color: var(--color-slate-400);
}
.row-slug {
    font-family: var(--font-mono, monospace);
    min-width: 0;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
}
.row-dot { color: var(--color-slate-300); }
.row-tags {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 0.25rem;
}
.row-tag {
    border: 1px dashed var(--color-amber-300);
    border-radius: 0.2rem;
    color: var(--color-amber-700);
    padding: 0 0.3rem;
    font-size: 0.68rem;
}
</style>

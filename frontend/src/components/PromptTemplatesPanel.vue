<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Badge from './Badge.vue'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import PromptCategoryBar from './PromptCategoryBar.vue'
import PromptFragmentEditor from './PromptFragmentEditor.vue'
import { useConfirm } from '../composables/useConfirm'
import { usePromptCategory } from '../composables/usePromptCategory'

const { confirm } = useConfirm()
const { t } = useI18n()

const templates = ref([])
const loading = ref(true)
const error = ref('')
const busy = ref('')
const saveError = ref('')

// slug of the row being edited, '__new__' while creating, or null.
const editing = ref(null)

const sortedTemplates = computed(() =>
  [...templates.value].sort((a, b) => {
    if (a.builtin && !b.builtin) return -1
    if (!a.builtin && b.builtin) return 1
    return (a.label || '').localeCompare(b.label || '')
  }),
)

const { chips, category, filtered: visibleTemplates, total, showBar } = usePromptCategory(sortedTemplates)

const editingTemplate = computed(() =>
  editing.value && editing.value !== '__new__'
    ? templates.value.find(t => t.slug === editing.value) || null
    : null)

async function load() {
  loading.value = true
  error.value = ''
  try {
    const result = await api.get('/prompt-templates?kind=fragment')
    templates.value = result.templates || []
  } catch (err) {
    error.value = err.message || String(err)
  } finally {
    loading.value = false
  }
}

function startNew() {
  editing.value = '__new__'
  saveError.value = ''
  error.value = ''
}

function startEdit(template) {
  // Toggle the inline editor open/closed under the clicked row.
  editing.value = editing.value === template.slug ? null : template.slug
  saveError.value = ''
  error.value = ''
}

function cancelEdit() {
  editing.value = null
  saveError.value = ''
}

async function onSave(payload) {
  saveError.value = ''
  busy.value = 'save'
  try {
    const result = editing.value === '__new__'
      ? await api.post('/prompt-templates', payload)
      : await api.patch(`/prompt-templates/${editing.value}`, payload)
    if (!result.ok) {
      saveError.value = result.error || t('guidance.prompt_templates_panel.save_failed')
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

async function deleteTemplate(template) {
  const ok = await confirm(
    t('guidance.prompt_templates_panel.delete_confirm_title'),
    t('guidance.prompt_templates_panel.delete_confirm_body', { label: template.label }),
    true,
  )
  if (!ok) return
  busy.value = `delete-${template.slug}`
  try {
    const result = await api.delete(`/prompt-templates/${template.slug}`)
    if (!result.ok) {
      error.value = result.error || t('guidance.prompt_templates_panel.delete_failed')
      return
    }
    await load()
  } catch (err) {
    error.value = err.message || String(err)
  } finally {
    busy.value = ''
  }
}

onMounted(load)
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.prompt_templates_panel.loading') }}</div>
  <div v-else>
    <div class="panel-toolbar">
      <p class="panel-intro">{{ t('guidance.prompt_templates_panel.intro') }}</p>
      <Button variant="primary" :disabled="editing === '__new__'" @click="startNew">
        {{ t('guidance.prompt_templates_panel.new_template') }}
      </Button>
    </div>

    <div v-if="error" class="alert alert-info">{{ error }}</div>

    <PromptCategoryBar v-if="showBar" v-model="category" :chips="chips" :total="total" />

    <Card :no-padding="true">
      <div class="overflow-x-auto">
      <table class="tbl">
        <thead>
          <tr>
            <th>{{ t('guidance.prompt_templates_panel.th_template') }}</th>
            <th>{{ t('guidance.prompt_templates_panel.th_applies_to') }}</th>
            <th class="text-right">{{ t('guidance.prompt_templates_panel.th_actions') }}</th>
          </tr>
        </thead>
        <tbody>
          <template v-for="tpl in visibleTemplates" :key="tpl.slug">
            <tr :class="{ 'row-editing': editing === tpl.slug, 'tbl-row-active': editing === tpl.slug }">
              <td>
                <div class="flex items-center gap-2">
                  <span class="font-medium">{{ tpl.label }}</span>
                  <Badge v-if="!tpl.builtin" color="blue" :label="t('guidance.prompt_templates_panel.custom_badge')" />
                </div>
                <div class="row-meta"><code class="row-slug">{{ tpl.slug }}</code></div>
                <div v-if="tpl.description" class="row-desc">{{ tpl.description }}</div>
              </td>
              <td>
                <span v-if="!(tpl.applies_to || []).length" class="text-slate-400">{{ t('guidance.prompt_templates_panel.all') }}</span>
                <span v-else class="flex flex-wrap gap-1">
                  <Badge v-for="p in tpl.applies_to" :key="p" color="gray" :label="p" />
                </span>
              </td>
              <td class="text-right actions-cell">
                <Button variant="secondary" size="sm" class="mr-1" @click="startEdit(tpl)">
                  {{ editing === tpl.slug ? t('common.actions.close') : t('common.actions.edit') }}
                </Button>
                <Button
                  variant="secondary"
                  size="sm"
                  :disabled="tpl.builtin || busy === `delete-${tpl.slug}`"
                  :title="tpl.builtin ? t('guidance.prompt_templates_panel.builtin_no_delete') : ''"
                  @click="deleteTemplate(tpl)"
                >
                  {{ t('common.actions.delete') }}
                </Button>
              </td>
            </tr>
          </template>
          <tr v-if="!sortedTemplates.length && editing !== '__new__'">
            <i18n-t keypath="guidance.prompt_templates_panel.empty" tag="td" colspan="3" class="empty-row" scope="global">
              <template #new><em>{{ t('guidance.prompt_templates_panel.new_template') }}</em></template>
            </i18n-t>
          </tr>
        </tbody>
      </table>
      </div>
      <div v-if="editing" class="editor-block">
        <i18n-t v-if="editingTemplate" keypath="guidance.prompt_templates_panel.editing" tag="div" class="editor-block-title" scope="global">
          <template #label><span class="font-medium">{{ editingTemplate.label }}</span></template>
        </i18n-t>
        <div v-else class="editor-block-title">{{ t('guidance.prompt_templates_panel.new_template') }}</div>
        <PromptFragmentEditor
          :template="editingTemplate"
          :busy="busy"
          :save-error="saveError"
          @save="onSave"
          @cancel="cancelEdit"
        />
      </div>
    </Card>
  </div>
</template>

<style scoped>
.panel-toolbar {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 1rem;
}
.panel-intro {
    font-size: 0.85rem;
    color: var(--color-slate-600);
    max-width: 48rem;
}
.empty-row {
    color: var(--color-slate-400);
    text-align: center;
    padding: 1.5rem;
    font-size: 0.875rem;
}
.actions-cell { white-space: nowrap; vertical-align: top; }
.row-meta {
    margin-top: 0.2rem;
    font-size: 0.72rem;
    color: var(--color-slate-400);
}
.row-slug { font-family: var(--font-mono, monospace); }
.row-desc {
    font-size: 0.75rem;
    color: var(--color-slate-600);
    margin-top: 0.25rem;
    max-width: 46rem;
    overflow-wrap: anywhere;
}
.editor-block {
    border-top: 1px solid var(--color-slate-200);
    padding: 1rem;
}
.editor-block-title {
    font-size: 0.8125rem;
    color: var(--color-slate-500);
    margin-bottom: 0.5rem;
}
</style>

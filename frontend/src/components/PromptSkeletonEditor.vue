<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from './ui/Button.vue'
import Tabs from './ui/Tabs.vue'
import { renderPreview, unknownVariables } from '../composables/usePromptPreview'
import { PROMPT_LOCALES, usePromptLocaleVersions } from '../composables/usePromptLocaleVersions'

const props = defineProps({
  skeleton: { type: Object, required: true },
  busy: { type: String, default: '' },
  saveError: { type: String, default: '' },
  initialLocale: { type: String, default: '' },
})
const emit = defineEmits(['save', 'cancel', 'reset'])

const { t } = useI18n()

const { locale, version, draft: draftBody, bodyDirty, loadError } =
  usePromptLocaleVersions(() => props.skeleton, props.initialLocale)
const bodyRef = ref(null)
// A message key + params, not text, so a locale switch re-renders a shown error.
const validationError = ref(null)

// Editable auto-tags: the custom session tags a run from this surface applies
// to its session. Slugs are normalized/validated server-side on save.
const draftTags = ref([...(props.skeleton.tags || [])])
const tagDraft = ref('')

watch(() => props.skeleton.tags, (tags) => { draftTags.value = [...(tags || [])] })

function addTag() {
  const slug = tagDraft.value.trim().toLowerCase()
  if (slug && !draftTags.value.includes(slug)) draftTags.value = [...draftTags.value, slug]
  tagDraft.value = ''
}

function removeTag(slug) {
  draftTags.value = draftTags.value.filter((t) => t !== slug)
}

function varToken(name) {
  return `{{${name}}}`
}

const vars = computed(() => version.value?.variables || props.skeleton.variables || [])
const unknownVars = computed(() => unknownVariables(draftBody.value, vars.value))
const preview = computed(() => renderPreview(draftBody.value, vars.value))
const unknownVarsLabel = computed(() => unknownVars.value.map(varToken).join(', '))
const tagsDirty = computed(
  () => JSON.stringify(draftTags.value) !== JSON.stringify(props.skeleton.tags || []),
)
const dirty = computed(() => bodyDirty.value || tagsDirty.value)

function insertVar(name) {
  const token = `{{${name}}}`
  const el = bodyRef.value
  if (!el) {
    draftBody.value += token
    return
  }
  // Insert at the caret (replacing any selection) instead of appending.
  const start = el.selectionStart ?? draftBody.value.length
  const end = el.selectionEnd ?? start
  const text = draftBody.value
  draftBody.value = text.slice(0, start) + token + text.slice(end)
  nextTick(() => {
    el.focus()
    const caret = start + token.length
    el.setSelectionRange(caret, caret)
  })
}

function onSave() {
  validationError.value = null
  if (!draftBody.value.trim()) {
    validationError.value = { key: 'guidance.prompt_skeleton_editor.body_empty' }
    return
  }
  if (unknownVars.value.length) {
    validationError.value = {
      key: 'guidance.prompt_skeleton_editor.unknown_vars_error',
      params: { vars: unknownVarsLabel.value },
    }
    return
  }
  emit('save', { body: draftBody.value, tags: draftTags.value, locale: locale.value })
}
</script>

<template>
  <div class="skeleton-editor">
    <div class="editor-head">
      <code class="text-xs text-slate-500">{{ skeleton.slug }}</code>
      <Tabs
        v-model="locale"
        :tabs="PROMPT_LOCALES"
        variant="segmented"
        :aria-label="t('guidance.prompt_skeleton_editor.locale_aria')"
        data-testid="prompt-locale-tabs"
      />
      <span
        v-if="version?.body_source === 'default'" class="locale-default"
        data-testid="prompt-locale-default"
      >{{ t('guidance.prompt_skeleton_editor.locale_default') }}</span>
      <Button
        variant="secondary" size="sm" class="editor-reset" :disabled="busy === 'reset'"
        data-testid="prompt-locale-reset" @click="emit('reset', locale)"
      >
        {{ t('guidance.prompt_skeleton_editor.reset_to_default') }}
      </Button>
    </div>

    <p v-if="version?.body_source === 'base'" class="alert alert-info mb-2" data-testid="prompt-locale-missing">
      {{ t('guidance.prompt_skeleton_editor.locale_missing') }}
    </p>
    <p v-if="loadError" class="alert alert-warn mb-2" role="alert">{{ loadError }}</p>

    <div v-if="vars.length" class="var-palette">
      <span class="palette-label">{{ t('guidance.prompt_skeleton_editor.variables') }}</span>
      <Button
        v-for="v in vars"
        :key="v.name"
        variant="ghost"
        size="sm"
        class="var-chip"
        :title="v.description || v.name"
        @click="insertVar(v.name)"
      >
        {{ varToken(v.name) }}
        <span v-if="v.required === false" class="var-optional">{{ t('guidance.prompt_skeleton_editor.opt') }}</span>
      </Button>
    </div>

    <div class="tag-editor">
      <span class="palette-label">{{ t('guidance.prompt_skeleton_editor.auto_tags') }}</span>
      <span class="tag-hint">{{ t('guidance.prompt_skeleton_editor.tag_hint') }}</span>
      <div class="tag-row">
        <span v-for="tag in draftTags" :key="tag" class="tag-pill">
          {{ tag }}
          <button
            type="button"
            class="tag-pill__x focus-visible:outline-2 focus-visible:outline-blue-500"
            :aria-label="t('guidance.prompt_skeleton_editor.remove_tag_aria', { tag })"
            @click="removeTag(tag)"
          >×</button>
        </span>
        <input
          v-model="tagDraft"
          type="text"
          class="tag-input focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
          :placeholder="t('guidance.prompt_skeleton_editor.add_tag_placeholder')"
          :aria-label="t('guidance.prompt_skeleton_editor.add_tag_aria')"
          maxlength="40"
          @keydown.enter.prevent="addTag"
          @keydown.,.prevent="addTag"
        >
      </div>
    </div>

    <div class="editor-grid">
      <label class="block">
        <span class="form-label">{{ t('guidance.prompt_skeleton_editor.body') }}</span>
        <textarea
          ref="bodyRef"
          v-model="draftBody"
          :disabled="!version"
          rows="18"
          data-testid="prompt-skeleton-body"
          class="topics-input w-full font-mono text-xs focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
        ></textarea>
      </label>
      <div class="block">
        <span class="form-label">{{ t('guidance.prompt_skeleton_editor.live_preview') }}</span>
        <pre class="preview-pane">{{ preview }}</pre>
      </div>
    </div>

    <div v-if="unknownVars.length" class="alert alert-warn mt-2">
      {{ t('guidance.prompt_skeleton_editor.unknown_vars_warn', { vars: unknownVarsLabel }) }}
    </div>
    <div v-if="validationError || saveError" class="alert alert-info mt-2" role="alert" data-testid="prompt-skeleton-error">
      {{ validationError ? t(validationError.key, validationError.params || {}) : saveError }}
    </div>

    <div class="mt-4 flex gap-2 justify-end">
      <Button variant="secondary" :disabled="busy === 'save'" @click="emit('cancel')">{{ t('common.actions.close') }}</Button>
      <Button
        variant="primary" :disabled="busy === 'save' || !dirty || unknownVars.length > 0"
        data-testid="prompt-skeleton-save" @click="onSave"
      >
        {{ busy === 'save' ? t('common.status.saving') : t('common.actions.save') }}
      </Button>
    </div>
  </div>
</template>

<style scoped>
.skeleton-editor {
    padding: 0.5rem 0.25rem 0.25rem;
}
.editor-head {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.5rem 1rem;
    margin-bottom: 0.75rem;
}
.editor-reset { margin-left: auto; }
.locale-default {
    font-size: 0.7rem;
    color: var(--color-fg-muted);
    border: 1px dashed var(--color-border-strong);
    border-radius: 0.25rem;
    padding: 0 0.35rem;
}
.var-palette {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem;
    margin-bottom: 0.75rem;
}
.palette-label {
    font-size: 0.7rem;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    color: var(--color-gray-500);
}
.var-chip {
    font-family: var(--font-mono, monospace);
    border: 1px solid var(--color-slate-300);
}
.var-optional {
    color: var(--color-slate-400);
    margin-left: 0.25rem;
}
.tag-editor {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.4rem 0.6rem;
    margin-bottom: 0.85rem;
}
.tag-hint {
    font-size: 0.72rem;
    color: var(--color-slate-500);
}
.tag-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.3rem;
    flex-basis: 100%;
}
.tag-pill {
    display: inline-flex;
    align-items: center;
    gap: 0.15rem;
    background: transparent;
    border: 1px dashed var(--color-amber-300);
    color: var(--color-amber-700);
    border-radius: 0.25rem;
    font-size: 0.72rem;
    padding: 0.1rem 0.35rem;
}
.tag-pill__x {
    cursor: pointer;
    opacity: 0.6;
    font-size: 0.85rem;
    line-height: 1;
}
.tag-pill__x:hover { opacity: 1; }
.tag-input {
    border: 1px solid var(--color-slate-300);
    border-radius: 0.25rem;
    font-size: 0.75rem;
    padding: 0.12rem 0.4rem;
    width: 7rem;
}
.editor-grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 0.75rem;
}
@media (max-width: 900px) {
    .editor-grid { grid-template-columns: 1fr; }
}
.preview-pane {
    background: var(--color-slate-50);
    border: 1px solid var(--color-slate-200);
    border-radius: 0.4rem;
    padding: 0.6rem;
    font-size: 0.72rem;
    line-height: 1.4;
    white-space: pre-wrap;
    word-break: break-word;
    max-height: 27rem;
    overflow: auto;
}
</style>

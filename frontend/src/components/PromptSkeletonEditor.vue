<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from './ui/Button.vue'
import { renderPreview, unknownVariables } from '../composables/usePromptPreview'

const props = defineProps({
  skeleton: { type: Object, required: true },
  busy: { type: String, default: '' },
  saveError: { type: String, default: '' },
})
const emit = defineEmits(['save', 'cancel', 'reset'])

const { t, locale } = useI18n()

const draftBody = ref(props.skeleton.body || '')
const bodyRef = ref(null)
// A message key + params, not text, so a locale switch re-renders a shown error.
const validationError = ref(null)

// Editable auto-tags: the custom session tags a run from this surface applies
// to its session. Slugs are normalized/validated server-side on save.
const draftTags = ref([...(props.skeleton.tags || [])])
const tagDraft = ref('')

// A row switch unmounts/remounts this editor, but a Reset mutates the body of
// the still-mounted skeleton in place — mirror it into the draft so Reset shows.
watch(() => props.skeleton.body, (body) => { draftBody.value = body || '' })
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

// The palette explains itself in the reader's language, not the prompt's.
function describe(v) {
  return v.descriptions?.[locale.value] || v.descriptions?.en || v.description || ''
}

const vars = computed(() => props.skeleton.variables || [])
const unknownVars = computed(() => unknownVariables(draftBody.value, vars.value))
const preview = computed(() => renderPreview(draftBody.value, vars.value))
const unknownVarsLabel = computed(() => unknownVars.value.map(varToken).join(', '))
const tagsDirty = computed(
  () => JSON.stringify(draftTags.value) !== JSON.stringify(props.skeleton.tags || []),
)
const dirty = computed(() => draftBody.value !== (props.skeleton.body || '') || tagsDirty.value)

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
  emit('save', { body: draftBody.value, tags: draftTags.value })
}
</script>

<template>
  <div class="skeleton-editor">
    <div class="editor-head">
      <code class="text-xs text-slate-500">{{ skeleton.slug }}</code>
      <Button variant="secondary" size="sm" :disabled="busy === 'reset'" @click="emit('reset')">
        {{ t('guidance.prompt_skeleton_editor.reset_to_default') }}
      </Button>
    </div>

    <section v-if="vars.length" class="var-panel" data-testid="prompt-var-panel"
             :aria-label="t('guidance.prompt_skeleton_editor.variables')">
      <span class="palette-label">{{ t('guidance.prompt_skeleton_editor.variables') }}</span>
      <ul class="var-rows">
        <li v-for="v in vars" :key="v.name" class="var-row" data-testid="prompt-var-row" :data-variable="v.name">
          <Button variant="ghost" size="sm" class="var-chip"
                  :aria-label="t('guidance.prompt_skeleton_editor.insert_var', { name: varToken(v.name) })"
                  @click="insertVar(v.name)">{{ varToken(v.name) }}</Button>
          <span class="var-req" :data-required="v.required !== false">
            {{ v.required === false ? t('guidance.prompt_skeleton_editor.opt') : t('guidance.prompt_skeleton_editor.required') }}
          </span>
          <span class="var-desc" data-testid="prompt-var-desc">{{ describe(v) }}</span>
          <code v-if="v.example" class="var-example">{{ t('guidance.prompt_skeleton_editor.example', { example: v.example }) }}</code>
        </li>
      </ul>
    </section>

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
          rows="18"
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
    <div v-if="validationError || saveError" class="alert alert-info mt-2">
      {{ validationError ? t(validationError.key, validationError.params || {}) : saveError }}
    </div>

    <div class="mt-4 flex gap-2 justify-end">
      <Button variant="secondary" :disabled="busy === 'save'" @click="emit('cancel')">{{ t('common.actions.close') }}</Button>
      <Button variant="primary" :disabled="busy === 'save' || !dirty || unknownVars.length > 0" @click="onSave">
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
    align-items: center;
    justify-content: space-between;
    gap: 1rem;
    margin-bottom: 0.75rem;
}
.var-panel {
    margin-bottom: 0.75rem;
    border: 1px solid var(--color-slate-200);
    border-radius: 0.4rem;
    padding: 0.45rem 0.6rem;
}
.var-rows {
    list-style: none;
    margin: 0.3rem 0 0;
    padding: 0;
    display: grid;
    gap: 0.2rem;
    max-height: 14rem;
    overflow: auto;
}
.var-row {
    display: grid;
    grid-template-columns: minmax(9rem, max-content) 3.5rem 1fr;
    align-items: baseline;
    gap: 0.5rem;
    font-size: 0.75rem;
}
.var-example {
    grid-column: 3;
    color: var(--color-slate-500);
    font-size: 0.7rem;
    overflow-wrap: anywhere;
}
.var-req { font-size: 0.68rem; color: var(--color-slate-500); }
.var-req[data-required="true"] { color: var(--color-amber-700); }
.var-desc { color: var(--color-slate-700); overflow-wrap: anywhere; }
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

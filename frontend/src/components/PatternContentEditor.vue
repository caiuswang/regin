<script setup>
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import { useFlash } from '../composables/useFlash'
import MarkdownContent from './MarkdownContent.vue'
import Button from './ui/Button.vue'

// Extracted from PatternDetailView (PR 2.4d). Owns editing/editBody/
// saving refs + startEditing/saveContent. Renders the body markdown
// view or the textarea editor depending on `editing`. The wrapping
// <section v-show="activeTab === 'content'"> stays in the parent because
// it gates on the parent-owned activeTab.
const props = defineProps({
  slug: { type: String, required: true },
  bodyMd: { type: String, default: '' },
  concealedTexts: { type: Array, default: () => [] },
})
const emit = defineEmits(['saved'])

const { t } = useI18n()
const { flash } = useFlash()

const editing = ref(false)
const editBody = ref('')
const saving = ref(false)

function startEditing() {
  editBody.value = props.bodyMd || ''
  editing.value = true
}

async function save() {
  saving.value = true
  const result = await api.post(`/patterns/${props.slug}/content`, {
    body: editBody.value,
  })
  saving.value = false
  if (!result.ok) {
    flash(result.msg || t('common.errors.failed_to_save'), 'error')
    return
  }
  flash(result.msg)
  editing.value = false
  emit('saved')
}

function cancel() {
  editing.value = false
}
</script>

<template>
  <div class="pdv-section-head">
    <h2 class="pdv-section-title">{{ t('guidance.pattern_content_editor.title') }}</h2>
    <div v-if="!editing">
      <Button
        variant="secondary"
        size="sm"
        @click="startEditing">{{ t('common.actions.edit') }}</Button>
    </div>
    <div v-else class="btn-row">
      <Button
        variant="primary"
        size="sm"
        :disabled="saving"
        @click="save">
        {{ saving ? t('guidance.pattern_content_editor.saving') : t('common.actions.save') }}
      </Button>
      <Button
        variant="secondary"
        size="sm"
        @click="cancel">{{ t('common.actions.cancel') }}</Button>
    </div>
  </div>
  <div v-if="editing">
    <textarea
      v-model="editBody"
      rows="30"
      :aria-label="t('guidance.pattern_content_editor.textarea_aria')"
      class="w-full font-mono text-sm border border-gray-300 rounded-lg px-4 py-3 focus:ring-2 focus:ring-blue-500 focus:border-transparent outline-none bg-gray-50"
      spellcheck="false"></textarea>
    <p class="text-xs text-gray-400 mt-1">
      {{ t('guidance.pattern_content_editor.hint') }}
    </p>
  </div>
  <MarkdownContent v-else :markdown="bodyMd" :concealed-texts="concealedTexts" />
</template>

<style scoped>
/* Copied from PatternDetailView when the content tab was extracted into
   this child. The parent's copies are `scoped`, so they did not reach
   this component's elements — the header row collapsed to block flow,
   stacking the title and Edit/Save buttons densely instead of laying
   them out on one row. (Same fix as PatternRulesPanel.) */
.pdv-section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.75rem;
  margin-bottom: 0.75rem;
}
.pdv-section-title {
  font-size: 1rem;
  font-weight: 600;
  color: var(--color-slate-900);
  margin: 0;
}
</style>

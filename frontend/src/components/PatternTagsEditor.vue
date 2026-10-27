<script setup>
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import { useFlash } from '../composables/useFlash'
import Button from './ui/Button.vue'
import Checkbox from './ui/Checkbox.vue'

// Extracted from PatternDetailView (PR 2.4a). Owns its three pieces of
// local state (editingTags, selectedTags, newTagName) plus the
// saveTags() POST. The parent provides the current tag list + the
// catalog of all tags (read-only); after a successful save the
// component emits `saved` so the parent can refresh its loaded data.
const props = defineProps({
  slug: { type: String, required: true },
  tags: { type: Array, default: () => [] },
  allTags: { type: Array, default: () => [] },
})
const emit = defineEmits(['saved'])

const { t } = useI18n()
const { flash } = useFlash()

const editing = ref(false)
const selectedTags = ref([])
const newTagName = ref('')

// Re-seed the checkbox selection whenever the parent loads/reloads the
// pattern. The parent used to do this inline inside its `load()` block;
// owning the local mirror here keeps the parent dumb.
watch(
  () => props.tags,
  (next) => {
    selectedTags.value = (next || []).map((tag) => tag.name)
  },
  { immediate: true },
)

async function save() {
  const result = await api.post(`/patterns/${props.slug}/tags`, {
    tags: selectedTags.value,
    new_tag: newTagName.value,
  })
  if (!result.ok) {
    flash(result.msg || t('guidance.pattern_tags_editor.save_failed'), 'error')
    return
  }
  flash(result.msg)
  newTagName.value = ''
  editing.value = false
  emit('saved')
}

function cancel() {
  editing.value = false
}

function toggleTag(name) {
  const i = selectedTags.value.indexOf(name)
  if (i === -1) selectedTags.value.push(name)
  else selectedTags.value.splice(i, 1)
}
</script>

<template>
  <template v-if="!editing">
    <span v-if="!tags?.length" class="pdv-meta-empty">{{ t('guidance.pattern_tags_editor.empty') }}</span>
    <router-link
      v-for="tag in tags"
      :key="tag.name"
      :to="{ path: '/patterns', query: { tag: tag.name } }"
      class="badge badge-gray hover:bg-gray-200 no-underline"
      >{{ tag.name }}</router-link>
    <button
      type="button"
      class="pdv-inline-edit focus-visible:outline-2 focus-visible:outline-blue-500"
      @click="editing = true">{{ t('common.actions.edit') }}</button>
  </template>
  <div v-else class="pdv-edit-form">
    <div class="flex flex-wrap gap-x-4 gap-y-1">
      <Checkbox
        v-for="tag in allTags"
        :key="tag.name"
        :model-value="selectedTags.includes(tag.name)"
        :label="tag.name"
        :aria-label="tag.name"
        @update:model-value="toggleTag(tag.name)" />
    </div>
    <div class="flex gap-2 items-end mt-3">
      <label class="pdv-field flex-1 max-w-xs">
        <span>{{ t('guidance.pattern_tags_editor.new_tag') }}</span>
        <input
          type="text"
          v-model="newTagName"
          :aria-label="t('guidance.pattern_tags_editor.new_tag_aria')"
          :placeholder="t('guidance.pattern_tags_editor.new_tag_placeholder')">
      </label>
      <Button variant="primary" size="sm" @click="save">{{ t('guidance.pattern_tags_editor.save') }}</Button>
      <Button variant="secondary" size="sm" @click="cancel">{{ t('common.actions.cancel') }}</Button>
    </div>
  </div>
</template>

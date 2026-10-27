<script setup>
import { ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import Input from './ui/Input.vue'
import Textarea from './ui/Textarea.vue'
import { useFlash } from '../composables/useFlash'

// Extracted from PatternsView. Owns the "Create new pattern" form. All of its
// fields are local to the form, so they live here rather than on the parent —
// keeping the markup and its directives off PatternsView's budget. The parent
// gates this with v-if="showCreate" (so the form mounts fresh, matching the
// old behavior where Cancel/Create always left the fields cleared) and listens
// for `close` to drop showCreate.
const props = defineProps({
  tags: { type: Array, default: () => [] },
  redirectTo: { type: String, default: 'patterns' },
})
const emit = defineEmits(['close'])

const { t } = useI18n()
const { flash } = useFlash()
const router = useRouter()

const newTitle = ref('')
const newSlug = ref('')
const newDescription = ref('')
const newTags = ref([])
const creating = ref(false)

function autoSlug() {
  if (!newSlug.value) {
    newSlug.value = newTitle.value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')
  }
}

async function createPattern() {
  if (!newTitle.value.trim()) { flash(t('guidance.pattern_create_form.title_required'), 'error'); return }
  creating.value = true
  const result = await api.post('/patterns/create', {
    title: newTitle.value.trim(),
    slug: newSlug.value.trim(),
    description: newDescription.value.trim(),
    tags: newTags.value,
  })
  creating.value = false
  if (result.ok) {
    flash(result.msg)
    router.push(`/${props.redirectTo}/${result.slug}`)
  } else {
    flash(result.msg || t('guidance.pattern_create_form.create_failed'), 'error')
  }
}
</script>

<template>
  <Card>
    <h2 class="card-header">{{ t('guidance.pattern_create_form.heading') }}</h2>
    <div class="grid grid-cols-1 sm:grid-cols-2 gap-4 max-w-2xl">
      <div>
        <label class="block text-sm font-medium text-slate-700 mb-1">{{ t('guidance.pattern_create_form.title') }}</label>
        <Input v-model="newTitle" type="text" :aria-label="t('guidance.pattern_create_form.title_aria')" @blur="autoSlug" :placeholder="t('guidance.pattern_create_form.title_placeholder')" />
      </div>
      <div>
        <label class="block text-sm font-medium text-slate-700 mb-1">{{ t('guidance.pattern_create_form.slug') }}</label>
        <Input v-model="newSlug" type="text" :aria-label="t('guidance.pattern_create_form.slug_aria')" :placeholder="t('guidance.pattern_create_form.slug_placeholder')" class="font-mono" />
      </div>
      <div class="col-span-2">
        <label class="block text-sm font-medium text-slate-700 mb-1">{{ t('guidance.pattern_create_form.description') }}</label>
        <Textarea v-model="newDescription" :rows="2" :aria-label="t('guidance.pattern_create_form.description_aria')" :placeholder="t('guidance.pattern_create_form.description_placeholder')" />
      </div>
      <div class="col-span-2" v-if="tags?.length">
        <label class="block text-sm font-medium text-slate-700 mb-1">{{ t('guidance.pattern_create_form.tags') }}</label>
        <div class="flex flex-wrap gap-1.5">
          <label v-for="tag in tags" :key="tag.name" class="tag-pick"
            :class="{ 'is-active': newTags.includes(tag.name) }">
            <input type="checkbox" :value="tag.name" v-model="newTags" :aria-label="tag.name" class="hidden">
            {{ tag.name }}
          </label>
        </div>
      </div>
    </div>
    <div class="mt-4 flex gap-2">
      <Button variant="primary" @click="createPattern" :disabled="creating">
        {{ creating ? t('guidance.pattern_create_form.creating') : t('common.actions.create') }}
      </Button>
      <Button variant="secondary" @click="emit('close')">
        {{ t('common.actions.cancel') }}
      </Button>
    </div>
  </Card>
</template>

<style scoped>
/* Tag pick chips (create form) */
.tag-pick {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
    font-size: 0.75rem;
    background: var(--color-slate-100);
    color: var(--color-slate-600);
    border-radius: 0.375rem;
    padding: 0.25rem 0.625rem;
    cursor: pointer;
    transition: background-color 150ms, color 150ms;
}

.tag-pick:hover { background: var(--color-slate-200); }

.tag-pick.is-active { background: var(--color-blue-100); color: var(--color-blue-800); font-weight: 500; }
</style>

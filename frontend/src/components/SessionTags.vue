<script setup>
// One session's tags rendered as chips, plus a compact add-tag control.
// Builtin category chips (user / topic-proposal / system) are colored and
// fixed; custom chips are neutral and carry an ✕ to remove. The "＋" reveals
// an inline slug input. Purely presentational — mutations are emitted up to
// SessionsView, which owns the API calls and row patching.
import { ref, nextTick } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from './ui/Button.vue'
import Icon from './ui/Icon.vue'

defineProps({
  tags: { type: Array, default: () => [] },
  traceId: { type: String, required: true },
})
const emit = defineEmits(['add', 'remove'])
const { t } = useI18n()

// Per-builtin tone. Custom tags share one neutral tone so they read as a
// distinct class from the intrinsic categories.
const BUILTIN_TONE = {
  user: 'tag-chip--user',
  'topic-proposal': 'tag-chip--proposal',
  system: 'tag-chip--system',
}

function chipClass(tag) {
  if (tag.builtin) return BUILTIN_TONE[tag.slug] || 'tag-chip--user'
  // Auto tags (derived from a prompt's `regin-tags:` marker) read as a
  // distinct, quieter class than hand-added custom tags.
  return tag.source === 'auto' ? 'tag-chip--auto' : 'tag-chip--custom'
}

function chipLabel(tag) {
  if (!tag.builtin || !BUILTIN_TONE[tag.slug]) return tag.slug
  return t(`sessions.session_tags.builtin.${tag.slug.replace(/-/g, '_')}`)
}

function chipTitle(tag) {
  if (tag.builtin) return t('sessions.session_tags.builtin_title', { slug: tag.slug })
  return tag.source === 'auto'
    ? t('sessions.session_tags.auto_title', { slug: tag.slug })
    : t('sessions.session_tags.custom_title', { slug: tag.slug })
}

const adding = ref(false)
const draft = ref('')
const inputEl = ref(null)

async function openAdd() {
  adding.value = true
  await nextTick()
  if (inputEl.value) inputEl.value.focus()
}

function cancelAdd() {
  adding.value = false
  draft.value = ''
}

function submitAdd() {
  const slug = draft.value.trim().toLowerCase()
  if (slug) emit('add', slug)
  cancelAdd()
}
</script>

<template>
  <span class="tag-chips">
    <span
      v-for="tag in tags"
      :key="tag.slug"
      class="tag-chip"
      :class="chipClass(tag)"
      :title="chipTitle(tag)"
    >
      {{ chipLabel(tag) }}
      <Button
        v-if="!tag.builtin"
        variant="ghost"
        class="tag-chip__x h-auto hover:bg-transparent focus-visible:outline-2 focus-visible:outline-blue-500"
        :aria-label="t('sessions.session_tags.remove', { slug: tag.slug })"
        :title="t('sessions.session_tags.remove', { slug: tag.slug })"
        @click.stop="emit('remove', tag.slug)"
      >
        <Icon name="x" :size="10" />
      </Button>
    </span>

    <span v-if="adding" class="tag-add" @click.stop>
      <input
        ref="inputEl"
        v-model="draft"
        type="text"
        class="tag-add__input focus-visible:outline-2 focus-visible:outline-blue-500"
        :placeholder="t('sessions.session_tags.placeholder')"
        :aria-label="t('sessions.session_tags.new_aria')"
        maxlength="40"
        @keydown.enter.prevent="submitAdd"
        @keydown.esc.prevent="cancelAdd"
        @blur="cancelAdd"
      >
      <!-- Explicit submit target: mobile soft keyboards don't reliably fire
           a keydown-Enter, and the return key blurs the field (→ cancelAdd)
           before it can submit. `@mousedown.prevent` submits without first
           blurring the input, so the tap lands the value on every device. -->
      <Button
        variant="ghost"
        class="tag-add__confirm h-auto p-0 focus-visible:outline-2 focus-visible:outline-blue-500"
        :aria-label="t('sessions.session_tags.save')"
        :title="t('sessions.session_tags.save')"
        @mousedown.prevent="submitAdd"
      >
        <Icon name="check" :size="12" />
      </Button>
    </span>
    <Button
      v-else
      variant="ghost"
      class="tag-add__btn h-auto hover:bg-transparent focus-visible:outline-2 focus-visible:outline-blue-500"
      :aria-label="t('sessions.session_tags.add_aria')"
      :title="t('sessions.session_tags.add_title')"
      @click.stop="openAdd"
    >{{ t('sessions.session_tags.add') }}</Button>
  </span>
</template>

<style scoped>
.tag-chips {
  align-items: center;
  display: inline-flex;
  flex-wrap: wrap;
  gap: 0.25rem;
}
.tag-chip {
  align-items: center;
  border-radius: 0.25rem;
  display: inline-flex;
  font-size: 10px;
  font-weight: 600;
  gap: 0.125rem;
  letter-spacing: 0.02em;
  line-height: 1;
  padding: 0.15rem 0.35rem;
  text-transform: uppercase;
}
.tag-chip--user {
  background: var(--color-slate-100);
  color: var(--color-slate-600);
}
.tag-chip--proposal {
  background: var(--color-violet-100);
  color: var(--color-violet-800);
}
.tag-chip--system {
  background: var(--color-sky-100);
  color: var(--color-sky-800);
}
.tag-chip--custom {
  background: var(--color-amber-100);
  color: var(--color-amber-800);
  text-transform: none;
  letter-spacing: normal;
}
/* Auto tags (from a prompt `regin-tags:` marker): quieter than hand-added
   amber chips — a tinted outline reads as "derived, not hand-picked". */
.tag-chip--auto {
  background: transparent;
  border: 1px dashed var(--color-amber-300);
  color: var(--color-amber-700);
  text-transform: none;
  letter-spacing: normal;
}
/* Padded hit area (with compensating negative margin so the chip's visual
   size is unchanged) — the bare 8×12 glyph was untappable on touch. */
.tag-chip__x {
  color: currentColor;
  cursor: pointer;
  font-size: 12px;
  line-height: 1;
  margin: -0.5rem -0.35rem -0.5rem -0.25rem;
  opacity: 0.6;
  padding: 0.5rem 0.35rem 0.5rem 0.25rem;
}
.tag-chip__x:hover {
  opacity: 1;
}
.tag-add__btn {
  border: 1px dashed var(--color-gray-300);
  border-radius: 0.25rem;
  color: var(--color-gray-500);
  cursor: pointer;
  font-size: 10px;
  line-height: 1;
  padding: 0.15rem 0.35rem;
}
.tag-add__btn:hover {
  border-color: var(--color-gray-400);
  color: var(--color-gray-700);
}
.tag-add {
  align-items: center;
  display: inline-flex;
  gap: 0.15rem;
}
.tag-add__input {
  border: 1px solid var(--color-blue-300);
  border-radius: 0.25rem;
  font-size: 11px;
  padding: 0.1rem 0.3rem;
  width: 6rem;
}
.tag-add__confirm {
  align-items: center;
  border: 1px solid var(--color-blue-300);
  border-radius: 0.25rem;
  color: var(--color-blue-600);
  cursor: pointer;
  display: inline-flex;
  font-size: 12px;
  justify-content: center;
  line-height: 1;
  min-height: 1.5rem;
  min-width: 1.5rem;
}
.tag-add__confirm:hover {
  background: var(--color-blue-50);
}
</style>

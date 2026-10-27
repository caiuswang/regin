<script setup>
// Everything a Pipeline list shows when it has no rows to show — and it
// always says which kind of nothing it is (I5): nothing exists, nothing
// matches, or this page is past the end. Three causes, three remedies; one
// sentence for all of them sends a reader to change a filter that is working.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from './ui/Button.vue'

const props = defineProps({
  //: 'loading' | 'error' | 'empty' | 'no-match' | 'past-end' | 'rows'
  state: { type: String, required: true },
  //: 'task' | 'feature' | 'defect' — each kind has its own whole sentences.
  noun: { type: String, required: true },
  total: { type: Number, default: 0 },
  page: { type: Number, default: 0 },
  dirtyCount: { type: Number, default: 0 },
  error: { type: String, default: '' },
  // The `empty` sentence, when the tab has something better to say than the
  // default — a queue that is clear is not a ledger that is empty.
  emptyText: { type: String, default: '' },
})
const emit = defineEmits(['retry', 'clear', 'first-page'])

const { t } = useI18n()
const say = (slug, named) => t(`common.list_status.${props.noun}.${slug}`, named)
const noMatch = computed(() => (props.dirtyCount === 1 ? say('no_match_filter')
  : props.dirtyCount > 1 ? say('no_match_filters', { n: props.dirtyCount }) : say('no_match_view')))
</script>

<template>
  <div v-if="state !== 'rows'" class="ls" :data-state="state" data-testid="list-status">
    <div v-if="state === 'loading'" class="ls-skeleton" aria-busy="true" :aria-label="t('common.list_status.loading_aria')">
      <div v-for="n in 3" :key="n" class="ls-skeleton-row" />
    </div>

    <div v-else-if="state === 'error'" class="ls-box ls-error" role="alert">
      <p>{{ error || say('error') }}</p>
      <Button variant="secondary" size="sm" data-testid="list-status-retry" @click="emit('retry')">
        {{ t('common.actions.retry') }}
      </Button>
    </div>

    <div v-else-if="state === 'empty'" class="ls-box">
      <p>{{ emptyText || say('empty') }}</p>
      <slot name="create" />
    </div>

    <div v-else-if="state === 'no-match'" class="ls-box">
      <p>{{ noMatch }}</p>
      <Button
        v-if="dirtyCount"
        variant="secondary"
        size="sm"
        data-testid="list-status-clear"
        @click="emit('clear')"
      >{{ t('common.actions.clear') }}</Button>
    </div>

    <div v-else-if="state === 'past-end'" class="ls-box">
      <p>{{ t('common.list_status.past_end', { page: page + 1, total }) }}</p>
      <Button variant="secondary" size="sm" data-testid="list-status-first" @click="emit('first-page')">
        {{ t('common.list_status.first_page') }}
      </Button>
    </div>
  </div>
</template>

<style scoped>
.ls-box {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    justify-content: center;
    gap: 0.5rem 0.75rem;
    border: 1px dashed var(--color-border-strong);
    border-radius: var(--radius-lg);
    padding: 1rem;
    font-size: 0.8125rem;
    color: var(--color-fg-muted);
    text-align: center;
}
.ls-error { border-style: solid; border-color: var(--color-danger, #b91c1c); color: var(--color-danger, #b91c1c); }
.ls-skeleton { display: flex; flex-direction: column; gap: 0.5rem; }
.ls-skeleton-row {
    height: 2.25rem;
    border-radius: var(--radius-md, 0.375rem);
    background: var(--color-surface-2);
    animation: ls-pulse 1.4s ease-in-out infinite;
}
@keyframes ls-pulse { 50% { opacity: 0.5; } }
@media (prefers-reduced-motion: reduce) {
    .ls-skeleton-row { animation: none; }
}
</style>

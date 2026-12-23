<script setup>
import { ref, watch } from 'vue'
import { RouterLink, useRoute } from 'vue-router'
import { useI18n } from 'vue-i18n'
import Button from '../components/ui/Button.vue'
import Icon from '../components/ui/Icon.vue'
import CodexDiffReview from '../components/trace/CodexDiffReview.vue'

const route = useRoute()
const { t } = useI18n()
const scope = ref()
watch(() => route.params.id, () => {
  scope.value = route.query.scope === 'workspace' ? 'workspace' : 'session'
}, { immediate: true })
</script>

<template>
  <main class="flex flex-col h-dvh overflow-y-auto bg-surface text-fg p-3 md:p-5 text-sm" data-testid="diff-page">
    <header class="flex flex-wrap items-center justify-between gap-2">
      <h1 class="text-lg font-semibold">{{ t('sessions.changes.title') }}</h1>
      <Button :as="RouterLink" :to="`/trace/sessions/${encodeURIComponent(route.params.id)}`" :aria-label="t('sessions.changes.back_session')" variant="ghost" size="sm">
        <Icon name="chevron-left" :size="14" />{{ t('sessions.changes.back_session') }}
      </Button>
    </header>
    <p class="mt-1 mb-3 text-fg-muted">{{ t(`sessions.changes.${scope}_hint`) }}</p>
    <CodexDiffReview :key="route.params.id" v-model:scope="scope" :trace-id="route.params.id" :page-query="route.query" />
  </main>
</template>

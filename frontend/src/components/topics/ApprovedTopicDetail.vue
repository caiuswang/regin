<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import { useRoute, useRouter } from 'vue-router'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import { useBusyAction } from '../../composables/useBusyAction'
import Badge from '../Badge.vue'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import MarkdownContent from '../MarkdownContent.vue'
import TopicReferencesTable from './TopicReferencesTable.vue'

const props = defineProps({
  repo: { type: String, required: true },
  data: { type: Object, default: null },
})

const emit = defineEmits(['refresh-all', 'error'])

const route = useRoute()
const router = useRouter()
const { confirm } = useConfirm()
const i18n = useI18n()
const { t } = i18n

const { startBusy, stopBusy, isBusy } = useBusyAction()

const allTopics = computed(() => props.data?.table || [])
const selectedTopic = computed(() => props.data?.selected_topic || null)
const selectedId = computed(() => props.data?.selected_topic_id || null)

const selectedIndex = computed(() => allTopics.value.findIndex((t) => t.id === selectedId.value))
const prevTopic = computed(() => {
  const i = selectedIndex.value
  return i > 0 ? allTopics.value[i - 1] : null
})
const nextTopic = computed(() => {
  const i = selectedIndex.value
  return i >= 0 && i < allTopics.value.length - 1 ? allTopics.value[i + 1] : null
})

const countsLine = computed(() => {
  const refs = selectedTopic.value?.ref_count || 0
  const edges = selectedTopic.value?.edge_count || 0
  return t('guidance.approved_topic_detail.counts', {
    refs: t('guidance.approved_topic_detail.refs', { n: refs }, refs),
    edges: t('guidance.approved_topic_detail.edges', { n: edges }, edges),
  })
})

function withQuery(next) {
  return { ...route.query, ...next }
}

function backToList() {
  router.replace({ query: withQuery({ tab: 'wiki', topic: undefined }) })
}

function chooseTopic(id) {
  if (!id) return
  router.replace({ query: withQuery({ tab: 'wiki', topic: id }) })
}

async function downgradeToDraft() {
  if (!selectedId.value) return
  startBusy('downgrade-topic')
  try {
    const result = await api.post(`/repos/${props.repo}/topics/${selectedId.value}/downgrade`, {})
    if (!result.ok) {
      emit('error', result.msg || result.error || t('guidance.approved_topic_detail.downgrade_failed'))
      return
    }
    await router.replace({
      query: withQuery({
        tab: 'proposals',
        proposal: result.id,
        // When downgrade appends a new revision onto the origin run, hop
        // straight to that revision so the user doesn't land on the prior
        // applied state. For legacy fresh-proposal results this is
        // undefined and the proposals view selects the latest revision.
        revision: result.revision_id || undefined,
        draft: undefined,
        topic: undefined,
      }),
    })
    emit('refresh-all')
  } catch (err) {
    emit('error', err.message || String(err))
  } finally {
    stopBusy()
  }
}

async function deleteTopic() {
  if (!selectedId.value) return
  const label = selectedTopic.value?.label || selectedId.value
  const ok = await confirm(
    t('guidance.approved_topic_detail.delete_title'),
    t('guidance.approved_topic_detail.delete_body', { label }),
    true,
  )
  if (!ok) return
  startBusy('delete-topic')
  try {
    const result = await api.post(`/repos/${props.repo}/topics/${selectedId.value}/delete`, {})
    if (!result.ok) {
      emit('error', result.msg || result.error || t('guidance.approved_topic_detail.delete_failed'))
      return
    }
    await router.replace({ query: withQuery({ tab: 'wiki', topic: undefined }) })
    emit('refresh-all')
  } catch (err) {
    emit('error', err.message || String(err))
  } finally {
    stopBusy()
  }
}

</script>

<template>
  <div v-if="!selectedTopic" class="topics-runs-empty">
    <i18n-t keypath="guidance.approved_topic_detail.not_found" tag="p" class="text-sm text-slate-600" scope="global">
      <template #id><code class="text-xs">{{ route.query.topic }}</code></template>
    </i18n-t>
    <Button
      variant="secondary"
      class="mt-3"
      @click="backToList"
    >{{ t('guidance.approved_topic_detail.back') }}</Button>
  </div>
  <div v-else class="topics-run-detail">
    <Card>
      <div class="topics-run-header-strip">
        <div class="topics-run-header-left">
          <Button
            variant="link"
            class="topics-back-link min-h-9"
            @click="backToList"
          >{{ t('guidance.approved_topic_detail.back') }}</Button>
          <h2 class="topics-run-title">{{ selectedTopic.label }}</h2>
          <div class="topics-run-header-id">
            <code class="text-xs text-slate-500">{{ selectedTopic.id }}</code>
            <Badge :color="selectedTopic.broken_ref_count ? 'red' : 'green'" :label="enumLabel(i18n, 'topic_status', selectedTopic.status || 'active')" />
            <span class="text-xs text-slate-500">{{ countsLine }}<span v-if="selectedTopic.broken_ref_count"> · {{ t('guidance.approved_topic_detail.broken_n', { n: selectedTopic.broken_ref_count }) }}</span></span>
            <span
              v-if="selectedTopic.recall"
              class="text-xs text-slate-500"
              :title="t('guidance.approved_topic_detail.recall_title')"
            >· {{ t('guidance.approved_topic_detail.recall', { read: selectedTopic.recall.read, exposure: selectedTopic.recall.exposure }) }}</span>
          </div>
        </div>
        <div class="topics-run-header-actions btn-row">
          <Button
            variant="secondary"
            size="sm"
            :disabled="!prevTopic"
            :title="prevTopic ? t('guidance.approved_topic_detail.prev_title', { label: prevTopic.label }) : t('guidance.approved_topic_detail.no_prev')"
            @click="chooseTopic(prevTopic?.id)"
          >{{ t('guidance.approved_topic_detail.prev') }}</Button>
          <Button
            variant="secondary"
            size="sm"
            :disabled="!nextTopic"
            :title="nextTopic ? t('guidance.approved_topic_detail.next_title', { label: nextTopic.label }) : t('guidance.approved_topic_detail.no_next')"
            @click="chooseTopic(nextTopic?.id)"
          >{{ t('guidance.approved_topic_detail.next') }}</Button>
          <span class="topics-run-header-divider" aria-hidden="true"></span>
          <Button
            variant="secondary"
            :disabled="isBusy()"
            @click="downgradeToDraft"
          >{{ isBusy('downgrade-topic') ? t('guidance.approved_topic_detail.downgrading') : t('guidance.approved_topic_detail.downgrade') }}</Button>
          <Button
            variant="danger"
            :disabled="isBusy()"
            :title="t('guidance.approved_topic_detail.delete_tooltip')"
            @click="deleteTopic"
          >{{ isBusy('delete-topic') ? t('guidance.approved_topic_detail.deleting') : t('common.actions.delete') }}</Button>
        </div>
      </div>
    </Card>

    <Card>
      <div class="space-y-5">
        <div>
          <p class="topics-detail-eyebrow">{{ t('guidance.approved_topic_detail.intent') }}</p>
          <p class="text-sm text-slate-700 mt-1 break-words">{{ selectedTopic.intent }}</p>
        </div>

        <div v-if="selectedTopic.aliases?.length">
          <p class="topics-detail-eyebrow">{{ t('guidance.approved_topic_detail.aliases') }}</p>
          <div class="flex flex-wrap gap-2 mt-2">
            <Badge v-for="alias in selectedTopic.aliases" :key="alias" color="gray" :label="alias" />
          </div>
        </div>

        <div v-if="selectedTopic.related?.length" class="topics-insight-strip">
          <div class="topics-strip-label">{{ t('guidance.approved_topic_detail.related') }}</div>
          <div class="flex flex-wrap gap-2">
            <Button
              v-for="edge in selectedTopic.related"
              :key="`${edge.type}:${edge.id}`"
              variant="secondary"
              class="max-w-full h-auto whitespace-normal break-words text-left"
              @click="chooseTopic(edge.id)"
            >
              {{ edge.type }}: {{ edge.label }}
            </Button>
          </div>
        </div>

        <TopicReferencesTable :refs="selectedTopic.refs || []" />

        <div v-if="selectedTopic.wiki_content" class="topics-markdown">
          <h3 class="topics-subsection-title">{{ t('guidance.approved_topic_detail.wiki_preview') }}</h3>
          <MarkdownContent :markdown="selectedTopic.wiki_content" />
        </div>
      </div>
    </Card>
  </div>
</template>

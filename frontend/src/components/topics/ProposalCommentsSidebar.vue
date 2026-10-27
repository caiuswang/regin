<script setup>
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import api from '../../api'
import { useConfirm } from '../../composables/useConfirm'
import { fmtLocalDateTime } from '../../utils/time.js'
import Badge from '../Badge.vue'
import Button from '../ui/Button.vue'
import ClampedText from '../ui/ClampedText.vue'
import Select from '../ui/Select.vue'
import ProposalReviewNoteCard from './ProposalReviewNoteCard.vue'

const { confirm } = useConfirm()
const i18n = useI18n()
const { t } = i18n

const props = defineProps({
  repoName: { type: String, required: true },
  proposalId: { type: String, default: '' },
  selectedTopic: { type: Object, default: null },
  threads: { type: Array, default: () => [] },
  readonly: { type: Boolean, default: false },
})

const emit = defineEmits(['updated', 'regenerate'])

const filterMode = ref('selected')
const composerAnchor = ref('general')
const composerBody = ref('')
const composerBusy = ref(false)
const composerError = ref('')
const replyingThreadId = ref(null)
const replyBusy = ref(false)
const replyDrafts = ref({})
const resolveBusyThreadId = ref(null)
const editingCommentId = ref(null)
const editDraft = ref('')
const commentBusy = ref(false)

const anchorOptions = computed(() => {
  const options = [
    {
      value: 'general',
      label: t('guidance.proposal_comments_sidebar.anchor.general'),
      anchorKind: 'general',
      proposalTopicId: null,
      anchor: { section: 'revision-overview' },
      quotedText: '',
    },
  ]
  if (!props.selectedTopic) return options
  options.push(
    {
      value: 'topic-summary',
      label: t('guidance.proposal_comments_sidebar.anchor.topic_summary'),
      anchorKind: 'proposal_summary',
      proposalTopicId: props.selectedTopic.id,
      anchor: { topic_id: props.selectedTopic.id, section: 'summary' },
      quotedText: props.selectedTopic.label || props.selectedTopic.id,
    },
    {
      value: 'topic-intent',
      label: t('guidance.proposal_comments_sidebar.anchor.topic_intent'),
      anchorKind: 'topic_field',
      proposalTopicId: props.selectedTopic.id,
      anchor: { topic_id: props.selectedTopic.id, field: 'intent' },
      quotedText: props.selectedTopic.intent || '',
    },
    {
      value: 'topic-aliases',
      label: t('guidance.proposal_comments_sidebar.anchor.topic_aliases'),
      anchorKind: 'topic_field',
      proposalTopicId: props.selectedTopic.id,
      anchor: { topic_id: props.selectedTopic.id, field: 'aliases' },
      quotedText: (props.selectedTopic.aliases || []).join(', '),
    },
    {
      value: 'wiki-preview',
      label: t('guidance.proposal_comments_sidebar.anchor.wiki_preview'),
      anchorKind: 'wiki_range',
      proposalTopicId: props.selectedTopic.id,
      anchor: { topic_id: props.selectedTopic.id, section: 'wiki-preview' },
      quotedText: `Wiki preview for ${props.selectedTopic.label || props.selectedTopic.id}`,
    },
  )
  return options
})

const activeAnchorOption = computed(() => (
  anchorOptions.value.find((option) => option.value === composerAnchor.value) || anchorOptions.value[0]
))

const sortedThreads = computed(() => {
  return [...props.threads].sort((a, b) => String(b.updated_at || '').localeCompare(String(a.updated_at || '')))
})

const visibleThreads = computed(() => {
  if (filterMode.value !== 'selected' || !props.selectedTopic) return sortedThreads.value
  return sortedThreads.value.filter((thread) => !thread.proposal_topic_id || thread.proposal_topic_id === props.selectedTopic.id)
})

const selectedTopicThreadCount = computed(() => {
  if (!props.selectedTopic) return 0
  return props.threads.filter((thread) => thread.proposal_topic_id === props.selectedTopic.id).length
})

function threadTargetLabel(thread) {
  if (thread.proposal_topic_id) {
    if (thread.anchor_kind === 'topic_field') {
      const field = thread.anchor?.field || t('guidance.proposal_comments_sidebar.target.field_fallback')
      return t('guidance.proposal_comments_sidebar.target.field', { topic: thread.proposal_topic_id, field })
    }
    if (thread.anchor_kind === 'wiki_range') return t('guidance.proposal_comments_sidebar.target.wiki', { topic: thread.proposal_topic_id })
    if (thread.anchor_kind === 'proposal_summary') return t('guidance.proposal_comments_sidebar.target.summary', { topic: thread.proposal_topic_id })
    return thread.proposal_topic_id
  }
  return t('guidance.proposal_comments_sidebar.target.general')
}

function threadTone(thread) {
  if (thread.resolution_state === 'addressed' || thread.resolution_state === 'resolved') return 'green'
  if (thread.resolution_state === 'dismissed') return 'gray'
  return 'yellow'
}

function isResolvedThread(thread) {
  return thread.resolution_state === 'resolved' || thread.resolution_state === 'dismissed'
}

function startReply(threadId) {
  replyingThreadId.value = threadId
  if (!replyDrafts.value[threadId]) replyDrafts.value[threadId] = ''
}

function cancelReply() {
  replyingThreadId.value = null
}

async function createThread() {
  if (!props.proposalId || composerBusy.value) return
  const body = composerBody.value.trim()
  if (!body) {
    composerError.value = t('guidance.proposal_comments_sidebar.body_required')
    return
  }
  composerBusy.value = true
  composerError.value = ''
  try {
    const option = activeAnchorOption.value
    const res = await api.post(`/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads`, {
      proposal_topic_id: option.proposalTopicId,
      kind: 'comment',
      anchor_kind: option.anchorKind,
      anchor: option.anchor,
      quoted_text: option.quotedText,
      body,
      author_kind: 'user',
    })
    if (res?.ok) {
      composerBody.value = ''
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.add_thread')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    composerBusy.value = false
  }
}

async function submitReply(threadId) {
  if (!props.proposalId || replyBusy.value) return
  const body = String(replyDrafts.value[threadId] || '').trim()
  if (!body) return
  replyBusy.value = true
  composerError.value = ''
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads/${threadId}/comments`,
      { body, author_kind: 'user' },
    )
    if (res?.ok) {
      replyDrafts.value[threadId] = ''
      replyingThreadId.value = null
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.reply')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    replyBusy.value = false
  }
}

async function setResolution(threadId, resolutionState) {
  if (!props.proposalId || resolveBusyThreadId.value) return
  resolveBusyThreadId.value = threadId
  composerError.value = ''
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads/${threadId}/resolution`,
      { resolution_state: resolutionState },
    )
    if (res?.ok) {
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.update_thread')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    resolveBusyThreadId.value = null
  }
}

async function dismissDrift(thread) {
  if (!props.proposalId || resolveBusyThreadId.value) return
  resolveBusyThreadId.value = thread.id
  composerError.value = ''
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads/${thread.id}/dismiss-drift`,
      {},
    )
    if (res?.ok) {
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.dismiss_drift')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    resolveBusyThreadId.value = null
  }
}

function startEditComment(comment) {
  editingCommentId.value = comment.id
  editDraft.value = comment.body || ''
  replyingThreadId.value = null
}

function cancelEditComment() {
  editingCommentId.value = null
  editDraft.value = ''
}

async function saveEditComment(threadId, commentId) {
  if (!props.proposalId || commentBusy.value) return
  const body = editDraft.value.trim()
  if (!body) return
  commentBusy.value = true
  composerError.value = ''
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads/${threadId}/comments/${commentId}/update`,
      { body },
    )
    if (res?.ok) {
      cancelEditComment()
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.edit_comment')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    commentBusy.value = false
  }
}

async function deleteComment(threadId, commentId, isLastComment) {
  if (!props.proposalId || commentBusy.value) return
  const message = isLastComment
    ? t('guidance.proposal_comments_sidebar.delete_last_body')
    : t('guidance.proposal_comments_sidebar.delete_body')
  if (!(await confirm(t('guidance.proposal_comments_sidebar.delete_title'), message, true))) return
  commentBusy.value = true
  composerError.value = ''
  try {
    const res = await api.post(
      `/repos/${props.repoName}/topics/proposals/${props.proposalId}/feedback-threads/${threadId}/comments/${commentId}/delete`,
      {},
    )
    if (res?.ok) {
      if (editingCommentId.value === commentId) cancelEditComment()
      emit('updated')
      return
    }
    composerError.value = res?.msg || res?.error || t('guidance.proposal_comments_sidebar.err.delete_comment')
  } catch (err) {
    composerError.value = err?.message || String(err)
  } finally {
    commentBusy.value = false
  }
}

watch(
  () => props.selectedTopic?.id,
  () => {
    if (filterMode.value === 'selected' && !props.selectedTopic) filterMode.value = 'all'
    composerAnchor.value = 'general'
    composerError.value = ''
    replyingThreadId.value = null
    cancelEditComment()
  },
)
</script>

<template>
  <section class="space-y-4" data-testid="proposal-comments-sidebar">
    <header class="space-y-1">
      <div class="flex items-center justify-between gap-2">
        <div>
          <h3 class="text-base font-semibold text-slate-900">{{ t('guidance.proposal_comments_sidebar.title') }}</h3>
          <p class="text-xs text-slate-500">{{ t('guidance.proposal_comments_sidebar.subtitle') }}</p>
        </div>
        <Badge color="purple" :label="String(threads.length)" />
      </div>
      <div class="flex flex-wrap gap-2 text-xs">
        <Button
          variant="secondary"
          size="sm"
          :class="{ 'border-blue-300 bg-blue-50 text-blue-900': filterMode === 'all' }"
          @click="filterMode = 'all'"
        >
          {{ t('guidance.proposal_comments_sidebar.all_threads') }}
        </Button>
        <Button
          v-if="selectedTopic"
          variant="secondary"
          size="sm"
          :class="{ 'border-blue-300 bg-blue-50 text-blue-900': filterMode === 'selected' }"
          @click="filterMode = 'selected'"
        >
          {{ t('guidance.proposal_comments_sidebar.selected_topic') }}
          <span class="ml-1 text-slate-500">({{ selectedTopicThreadCount }})</span>
        </Button>
      </div>
    </header>

    <div class="space-y-2 rounded border border-slate-200 bg-slate-50 p-3">
      <label class="block text-xs text-slate-600">
        {{ t('guidance.proposal_comments_sidebar.anchor_label') }}
        <Select
          v-model="composerAnchor"
          :options="anchorOptions"
          block
          :aria-label="t('guidance.proposal_comments_sidebar.anchor_label')"
          class="mt-1"
        />
      </label>
      <label class="block text-xs text-slate-600">
        {{ t('guidance.proposal_comments_sidebar.comment_label') }}
        <textarea
          v-model="composerBody"
          rows="4"
          class="mt-1 w-full topics-input text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
          :placeholder="t('guidance.proposal_comments_sidebar.comment_placeholder')"
        />
      </label>
      <p v-if="composerError" class="text-xs text-red-700">{{ composerError }}</p>
      <p v-if="readonly" class="text-xs text-slate-500">
        {{ t('guidance.proposal_comments_sidebar.readonly') }}
      </p>
      <div v-else class="flex justify-end">
        <Button
          variant="primary"
          :disabled="composerBusy || !proposalId"
          @click="createThread"
        >
          {{ composerBusy ? t('guidance.proposal_comments_sidebar.adding') : t('guidance.proposal_comments_sidebar.add_thread') }}
        </Button>
      </div>
    </div>

    <div v-if="!visibleThreads.length" class="rounded border border-dashed border-slate-300 bg-white px-4 py-5 text-sm text-slate-500">
      {{ t('guidance.proposal_comments_sidebar.empty') }}
    </div>

    <template v-for="thread in visibleThreads" :key="thread.id">
      <ProposalReviewNoteCard
        v-if="thread.kind === 'review_note'"
        :thread="thread"
        :readonly="readonly"
        :busy="resolveBusyThreadId === thread.id"
        @regenerate="(topicIds) => emit('regenerate', topicIds)"
        @dismiss="setResolution(thread.id, 'dismissed')"
      />
      <div v-else class="rounded border border-slate-200 bg-white p-3 space-y-3">
      <div class="flex items-start justify-between gap-3">
        <div class="space-y-1 min-w-0">
          <div class="flex flex-wrap items-center gap-2">
            <Badge :color="threadTone(thread)" :label="enumLabel(i18n, 'resolution_state', thread.resolution_state || 'open')" />
            <span class="text-xs font-medium text-slate-700">{{ threadTargetLabel(thread) }}</span>
            <span v-if="thread.revision_number" class="text-[11px] text-slate-500">
              {{ t('guidance.proposal_comments_sidebar.opened_in', { n: thread.revision_number }) }}
            </span>
            <span v-if="thread.resolution_state === 'addressed' && thread.addressed_in_revision_number" class="text-[11px] text-slate-500">
              {{ t('guidance.proposal_comments_sidebar.addressed_in', { n: thread.addressed_in_revision_number }) }}
            </span>
          </div>
          <p v-if="thread.quoted_text" class="text-xs text-slate-500 line-clamp-3 break-words">“{{ thread.quoted_text }}”</p>
        </div>
        <div class="text-[11px] text-slate-400 whitespace-nowrap">{{ fmtLocalDateTime(thread.updated_at) }}</div>
      </div>

      <div class="space-y-2">
        <article v-for="comment in (thread.comments || [])" :key="comment.id" class="rounded border border-slate-200 bg-slate-50 px-3 py-2">
          <div class="flex items-center justify-between gap-2 text-[11px] text-slate-500">
            <span class="font-medium uppercase tracking-wide">{{ comment.author_kind }}</span>
            <span>{{ fmtLocalDateTime(comment.created_at) }}</span>
          </div>
          <template v-if="editingCommentId === comment.id && !readonly">
            <textarea
              v-model="editDraft"
              rows="3"
              class="mt-1 w-full topics-input text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
            />
            <div class="mt-1 flex justify-end gap-2">
              <Button
                variant="secondary"
                size="sm"
                :disabled="commentBusy"
                @click="cancelEditComment"
              >
                {{ t('common.actions.cancel') }}
              </Button>
              <Button
                variant="primary"
                size="sm"
                :disabled="commentBusy || !editDraft.trim()"
                @click="saveEditComment(thread.id, comment.id)"
              >
                {{ commentBusy ? t('common.status.saving') : t('common.actions.save') }}
              </Button>
            </div>
          </template>
          <template v-else>
            <ClampedText :lines="6" class="mt-1">
              <p class="whitespace-pre-wrap break-words text-sm text-slate-800">{{ comment.body }}</p>
            </ClampedText>
            <div v-if="!readonly" class="mt-1 flex justify-end gap-2">
              <Button
                variant="link"
                class="text-[11px] text-slate-500 hover:text-blue-700"
                @click="startEditComment(comment)"
              >
                {{ t('common.actions.edit') }}
              </Button>
              <Button
                variant="link"
                class="text-[11px] text-slate-500 hover:text-red-700"
                :disabled="commentBusy"
                @click="deleteComment(thread.id, comment.id, (thread.comments || []).length === 1)"
              >
                {{ t('common.actions.delete') }}
              </Button>
            </div>
          </template>
        </article>
      </div>

       <div v-if="replyingThreadId === thread.id && !readonly" class="space-y-2">
        <textarea
          v-model="replyDrafts[thread.id]"
          rows="3"
          class="w-full topics-input text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2"
          :placeholder="t('guidance.proposal_comments_sidebar.reply_placeholder')"
        />
        <div class="flex justify-end gap-2">
          <Button
            variant="secondary"
            size="sm"
            :disabled="replyBusy"
            @click="cancelReply"
          >
            {{ t('common.actions.cancel') }}
          </Button>
          <Button
            variant="primary"
            size="sm"
            :disabled="replyBusy"
            @click="submitReply(thread.id)"
          >
            {{ replyBusy ? t('guidance.proposal_comments_sidebar.replying') : t('guidance.proposal_comments_sidebar.reply') }}
          </Button>
        </div>
      </div>
       <div v-else-if="!readonly" class="flex justify-end gap-2">
        <Button
          v-if="thread.kind === 'content_drift' && !isResolvedThread(thread)"
          variant="secondary"
          size="sm"
          :disabled="resolveBusyThreadId === thread.id"
          :title="t('guidance.proposal_comments_sidebar.dismiss_drift_title')"
          @click="dismissDrift(thread)"
        >
          {{ resolveBusyThreadId === thread.id ? t('guidance.proposal_comments_sidebar.dismissing') : t('guidance.proposal_comments_sidebar.not_real_drift') }}
        </Button>
        <Button
          v-if="!isResolvedThread(thread)"
          variant="secondary"
          size="sm"
          :disabled="resolveBusyThreadId === thread.id"
          @click="setResolution(thread.id, 'resolved')"
        >
          {{ resolveBusyThreadId === thread.id ? t('guidance.proposal_comments_sidebar.resolving') : t('guidance.proposal_comments_sidebar.resolve') }}
        </Button>
        <Button
          v-else
          variant="secondary"
          size="sm"
          :disabled="resolveBusyThreadId === thread.id"
          @click="setResolution(thread.id, 'open')"
        >
          {{ resolveBusyThreadId === thread.id ? t('guidance.proposal_comments_sidebar.reopening') : t('guidance.proposal_comments_sidebar.reopen') }}
        </Button>
        <Button
          variant="secondary"
          size="sm"
          @click="startReply(thread.id)"
        >
          {{ t('guidance.proposal_comments_sidebar.reply') }}
        </Button>
      </div>
      </div>
    </template>
  </section>
</template>

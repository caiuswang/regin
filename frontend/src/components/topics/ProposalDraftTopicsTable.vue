<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { topicReviewStatusColor } from '../../composables/useBadgeColor'
import { isPendingTopic } from '../../utils/proposalApply'
import Badge from '../Badge.vue'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'

const props = defineProps({
  draftTopics: { type: Array, default: () => [] },
  selectedDraftTopicId: { type: [String, Number], default: null },
  // Proposal-topic ids that carry an open content-drift note. Rendered as a
  // red `drift` badge in the Status cell so a drifted wiki is spottable among
  // rows that otherwise all read `accepted`.
  driftTopicIds: { type: Array, default: () => [] },
  // True when the proposal is ready + on the latest revision, so a bulk
  // apply is allowed. Gated by the parent (ProposalRunDetail).
  canApplyAll: { type: Boolean, default: false },
  applyingAll: { type: Boolean, default: false },
})

const emit = defineEmits(['select', 'apply-all'])
const { t } = useI18n()

const pendingCount = computed(() => props.draftTopics.filter(isPendingTopic).length)
</script>

<template>
  <Card :no-padding="true">
    <div class="topics-panel-header">
      <div>
        <h2>{{ t('guidance.proposal_draft_topics_table.title') }}</h2>
        <p class="topics-panel-caption">{{ t('guidance.proposal_draft_topics_table.caption') }}</p>
      </div>
      <div class="flex items-center gap-3">
        <Button
          v-if="canApplyAll && pendingCount > 0"
          variant="primary"
          size="sm"
          :disabled="applyingAll"
          data-testid="apply-all-topics"
          @click="emit('apply-all')"
        >{{ applyingAll ? t('guidance.proposal_draft_topics_table.applying') : t('guidance.proposal_draft_topics_table.apply_all', { n: pendingCount }) }}</Button>
        <Badge color="purple" :label="String(draftTopics.length)" />
      </div>
    </div>
    <div class="overflow-x-auto">
    <table class="tbl tbl-workbench">
      <thead>
        <tr>
          <th>{{ t('guidance.proposal_draft_topics_table.col.label') }}</th>
          <th>{{ t('guidance.proposal_draft_topics_table.col.status') }}</th>
          <th class="text-right">{{ t('guidance.proposal_draft_topics_table.col.evidence') }}</th>
          <th class="text-right">{{ t('guidance.proposal_draft_topics_table.col.refs') }}</th>
          <th class="text-right">{{ t('guidance.proposal_draft_topics_table.col.threads') }}</th>
        </tr>
      </thead>
      <tbody>
        <tr
          v-for="topic in draftTopics"
          :key="topic.id"
          class="topics-row-selectable cursor-pointer"
          :class="{ 'tbl-row-active': topic.id === selectedDraftTopicId }"
          @click="emit('select', topic.id)"
        >
          <td>
            <button type="button" class="topics-row-button focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-2" @click.stop="emit('select', topic.id)">
              <div class="topics-row-title">{{ topic.label }}</div>
              <div class="topics-row-meta line-clamp-2">{{ topic.intent_preview }}</div>
            </button>
          </td>
          <td>
            <span class="inline-flex flex-wrap items-center gap-1">
              <Badge :color="topicReviewStatusColor(topic.review_status)" :label="topic.review_status" />
              <Badge v-if="driftTopicIds.includes(topic.id)" color="red" :label="t('guidance.proposal_draft_topics_table.drift')" />
            </span>
          </td>
          <td class="text-right">{{ topic.evidence_count }}</td>
          <td class="text-right">{{ topic.proposed_ref_count }}</td>
          <td class="text-right">{{ topic.feedback_thread_count || 0 }}</td>
        </tr>
        <tr v-if="!draftTopics.length">
          <td colspan="5" class="text-gray-500">{{ t('guidance.proposal_draft_topics_table.empty') }}</td>
        </tr>
      </tbody>
    </table>
    </div>
  </Card>
</template>

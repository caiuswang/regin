<script setup>
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import Badge from '../Badge.vue'
import Button from '../ui/Button.vue'
import RegenerateScopeMenu from './RegenerateScopeMenu.vue'
import { AGO_DATED, fmtAgo } from '../../utils/time.js'

const props = defineProps({
  selectedRun: { type: Object, default: null },
  prevRun: { type: Object, default: null },
  nextRun: { type: Object, default: null },
  isActiveRun: { type: Boolean, default: false },
  selectedProposalReviewState: { type: String, default: 'draft' },
  selectedRevision: { type: Object, default: null },
  selectedRevisionIsLatest: { type: Boolean, default: true },
  selectedProposalId: { type: String, default: '' },
  regenerateTopics: { type: Array, default: () => [] },
  driftTopicIds: { type: Array, default: () => [] },
  busyAction: { type: String, default: '' },
})

const emit = defineEmits([
  'back',
  'choose-run',
  'stop',
  'update-review-state',
  'regenerate',
  'delete',
])

const i18n = useI18n()
const { t } = i18n

function isBusy(action = '') {
  if (!props.busyAction) return false
  return action ? props.busyAction === action : true
}

function proposalStateColor(state) {
  if (state === 'completed') return 'green'
  if (state === 'failed' || state === 'timed_out') return 'red'
  if (state === 'waiting_for_permission') return 'yellow'
  if (state === 'running' || state === 'queued') return 'blue'
  if (state === 'cancelled') return 'gray'
  return 'gray'
}

function proposalReviewColor(status) {
  if (status === 'ready_to_apply') return 'green'
  if (status === 'changes_requested') return 'yellow'
  if (status === 'partially_applied') return 'blue'
  if (status === 'applied') return 'green'
  return 'gray'
}
</script>

<template>
  <div class="topics-run-header-strip">
    <div class="topics-run-header-left">
      <Button
        variant="link"
        class="topics-back-link min-h-9"
        @click="emit('back')"
      >{{ t('guidance.proposal_run_header.back_to_runs') }}</Button>
      <h2 class="topics-run-title" :title="selectedRun.topic_request || ''">{{ selectedRun.title || t('guidance.proposal_run_header.untitled') }}</h2>
      <div class="topics-run-header-id">
        <code class="text-xs text-slate-500">{{ selectedRun.id }}</code>
        <span v-if="fmtAgo(selectedRun.last_activity_at, AGO_DATED)" class="text-xs text-slate-500">{{ t('guidance.proposal_run_header.updated', { ago: fmtAgo(selectedRun.last_activity_at, AGO_DATED) }) }}</span>
        <Badge :color="proposalStateColor(selectedRun.state)" :label="enumLabel(i18n, 'proposal_state', selectedRun.state || 'completed')" />
        <span class="text-xs text-slate-500">{{ selectedRun.provider }}<span v-if="selectedRun.agent"> · {{ selectedRun.agent }}</span></span>
        <Badge
          :color="proposalReviewColor(selectedProposalReviewState)"
          :label="selectedProposalReviewState.replaceAll('_', ' ')"
        />
        <Badge
          v-if="selectedRevision"
          :color="selectedRevisionIsLatest ? 'blue' : 'gray'"
          :label="t(selectedRevisionIsLatest ? 'guidance.proposal_run_header.revision_latest' : 'guidance.proposal_run_header.revision', { n: selectedRevision.revision_number })"
        />
      </div>
    </div>
    <div class="topics-run-header-actions btn-row">
      <Button
        variant="secondary"
        size="sm"
        :disabled="!prevRun"
        :title="prevRun ? t('guidance.proposal_run_header.prev_title', { id: prevRun.id }) : t('guidance.proposal_run_header.no_earlier')"
        @click="emit('choose-run', prevRun?.id)"
      >{{ t('guidance.proposal_run_header.prev') }}</Button>
      <Button
        variant="secondary"
        size="sm"
        :disabled="!nextRun"
        :title="nextRun ? t('guidance.proposal_run_header.next_title', { id: nextRun.id }) : t('guidance.proposal_run_header.no_later')"
        @click="emit('choose-run', nextRun?.id)"
      >{{ t('guidance.proposal_run_header.next') }}</Button>
      <span class="topics-run-header-divider" aria-hidden="true"></span>
      <Button
        v-if="isActiveRun"
        variant="danger"
        :disabled="isBusy()"
        :title="t('guidance.proposal_run_header.stop_title')"
        @click="emit('stop')"
      >{{ isBusy('stop-proposal') ? t('guidance.proposal_run_header.stopping') : t('common.actions.stop') }}</Button>
      <Button
        v-if="!['applied', 'partially_applied'].includes(selectedProposalReviewState)"
        variant="secondary"
        :disabled="isBusy() || !selectedRevisionIsLatest"
        @click="emit('update-review-state', 'changes_requested')"
      >{{ t('guidance.proposal_run_header.request_changes') }}</Button>
      <Button
        v-if="!['ready_to_apply', 'partially_applied', 'applied'].includes(selectedProposalReviewState)"
        variant="primary"
        :disabled="isBusy() || !selectedRevisionIsLatest"
        @click="emit('update-review-state', 'ready_to_apply')"
      >{{ t('guidance.proposal_run_header.mark_ready') }}</Button>
      <RegenerateScopeMenu
        :topics="regenerateTopics"
        :drift-topic-ids="driftTopicIds"
        :disabled="isBusy() || !selectedProposalId || !selectedRevisionIsLatest"
        :busy="isBusy('regenerate-proposal')"
        @regenerate="(ids) => emit('regenerate', ids)"
      />
      <Button
        variant="danger"
        :disabled="isBusy()"
        @click="emit('delete')"
      >{{ t('guidance.proposal_run_header.delete_run') }}</Button>
    </div>
  </div>
</template>

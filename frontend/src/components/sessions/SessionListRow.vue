<script setup>
// Desktop session-list row. A CSS grid rather than a <tr>: the row's identity
// column stacks a title line over a metadata line, which a table cell can lay
// out but can't keep aligned with the sticky column header without a shared
// track definition — the grid template lives once in `--session-cols`
// (SessionsView) and both the header and every row read it.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { endedReasonLabel } from '../../utils/endedReason.js'
import { shortTraceId } from '../../utils/traceFormatters.js'
import { sessionLivenessWithClock, serverAgeMs } from '../../utils/sessionActivity.js'
import { AGO_SESSION, fmtAge, fmtDuration } from '../../utils/time.js'
import { phaseLabel, statusOfRow, statusLabel as labelOf } from '../../utils/sessionStatus.js'
import {
  activityMoreLabel, activityMoreTitle, otherRepoTitle,
  featureLine, featureListTitle, featureMoreLabel, primaryRepo, rowTitle,
  rowTitleFull, shortTestName, timeTitle, totalMs,
} from '../../utils/sessionRowFormat.js'
import { useCopy } from '../../composables/useCopy.js'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'
import SessionTags from '../SessionTags.vue'
import SessionAgentIcon from './SessionAgentIcon.vue'
import SessionContextMeter from './SessionContextMeter.vue'
import { useNotificationCenter } from '../../composables/useNotificationCenter.js'

const props = defineProps({
  s: { type: Object, required: true },
  selected: { type: Boolean, default: false },
  isDeleting: { type: Boolean, default: false },
  isClosing: { type: Boolean, default: false },
  // { local, utc, atMs } server-clock anchor from the list envelope
  // (useServerClock) — keeps "ago" / active ages timezone-safe.
  clock: { type: Object, default: null },
})

const emit = defineEmits(['toggle', 'delete', 'close', 'add-tag', 'remove-tag'])

const i18n = useI18n()
const { t } = i18n
const { copyText, isCopied } = useCopy()
// The list is where you go looking for "which one needs me". A blocker that
// only lives in a banner you dismissed leaves that question unanswered here.
const { awaitingTraceIds, resumedTraceId, waitedForTrace } = useNotificationCenter()

const awaiting = computed(() => awaitingTraceIds.value.has(props.s.trace_id))
const resumed = computed(() => resumedTraceId.value === props.s.trace_id)

const liveness = computed(() => sessionLivenessWithClock(props.s, props.clock))
const repo = computed(() => primaryRepo(props.s))
const idLabel = computed(() => `${shortTraceId(props.s.trace_id, 12)}…`)

// The class keys on the canonical status, the text on its shared label — so
// a multi-word label can never leak into a selector.
const status = computed(() => statusOfRow(props.s, liveness.value))
const statusLabel = computed(() => labelOf(status.value))

// Row highlight follows the resolved status, not raw recency — a run regin
// holds is alive whether or not it emitted a span in the last ten minutes.
const active = computed(() => ['working', 'idle'].includes(status.value))

const statusTitle = computed(() => {
  // A runner verdict explains itself; the recency prose below is about a
  // session nobody is holding and would be wrong here.
  if (props.s.runner_phase && !['ended', 'closed'].includes(status.value)) {
    return status.value === 'idle'
      ? t('sessions.session_list_row.status_title.held_idle')
      : t('sessions.session_list_row.status_title.runner', { phase: phaseLabel(props.s.runner_phase) })
  }
  if (status.value === 'idle') return t('sessions.session_list_row.status_title.idle')
  if (liveness.value === 'closed') return t('sessions.session_list_row.status_title.closed')
  if (liveness.value === 'ended') {
    return props.s.ended_reason
      ? t('sessions.session_list_row.status_title.reason', { reason: endedReasonLabel(i18n, props.s.ended_reason) })
      : t('sessions.session_list_row.status_title.session_end')
  }
  if (liveness.value === 'active') {
    return props.s.status === 'active'
      ? t('sessions.session_list_row.status_title.start_no_end')
      : t('sessions.session_list_row.status_title.recent')
  }
  return props.s.status === 'active'
    ? t('sessions.session_list_row.status_title.lost_end')
    : t('sessions.session_list_row.status_title.none')
})

const workTitle = computed(() => {
  const idle = fmtDuration(props.s.idle_ms, 'units')
  return props.s.active_pct != null
    ? t('sessions.session_list_row.work_title_pct', { pct: props.s.active_pct, idle })
    : t('sessions.session_list_row.work_title', { idle })
})
</script>

<template>
  <div
    class="srow"
    :class="{ 'srow--selected': selected, 'srow--active': active, 'srow--awaiting': awaiting }"
  >
    <div class="srow__cell srow__check">
      <Checkbox
        :model-value="selected"
        @update:model-value="(v, mods) => emit('toggle', v, Boolean(mods?.shiftKey))"
        :aria-label="t('sessions.session_list_row.select', { id: shortTraceId(s.trace_id) })"
      />
    </div>

    <div class="srow__cell srow__icon">
      <SessionAgentIcon :s="s" />
    </div>

    <div class="srow__cell srow__ident">
      <div v-if="featureLine(s)" class="srow__feature" data-testid="session-feature-line" :title="featureListTitle(s)">
        <span class="srow__feature-text">{{ featureLine(s) }}</span>
        <span v-if="featureMoreLabel(s)" class="srow__feature-more">{{ featureMoreLabel(s) }}</span>
      </div>
      <router-link :to="`/trace/sessions/${s.trace_id}`" class="srow__title" :title="rowTitleFull(s)">
        <span v-if="rowTitle(s)" class="srow__title-text">{{ rowTitle(s) }}</span>
        <span v-else class="srow__title-empty">{{ t('sessions.session_list_row.no_prompt') }}</span>
      </router-link>
      <div class="srow__meta">
        <span
          v-if="awaiting"
          class="srow__awaiting"
          :title="t('sessions.session_list_row.awaiting_title', { wait: waitedForTrace(s.trace_id) })"
        >
          <span class="srow__awaiting-dot" aria-hidden="true"></span>
          {{ t('sessions.session_list_row.awaiting', { wait: waitedForTrace(s.trace_id) }) }}
        </span>
        <span v-else-if="resumed" class="srow__resumed">{{ t('sessions.session_list_row.resumed') }}</span>
        <span class="srow__status" :class="`srow__status--${status}`" :title="statusTitle">
          <span class="srow__status-dot" aria-hidden="true"></span>{{ statusLabel }}
        </span>
        <code class="srow__id" :title="s.trace_id">{{ idLabel }}</code>
        <Button
          variant="ghost"
          size="sm"
          :class="['srow__copy focus-visible:outline-2 focus-visible:outline-blue-500',
                   { 'srow__copy--done': isCopied(s.trace_id) }]"
          :title="t('sessions.session_list_row.copy_id')"
          :aria-label="t('sessions.session_list_row.copy_id_aria', { id: s.trace_id })"
          @click.stop="copyText(s.trace_id)"
        >
          <svg viewBox="0 0 16 16" aria-hidden="true">
            <rect x="5.5" y="5.5" width="8" height="8" rx="1.2" />
            <path d="M3.5 10.5h-1a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1h7a1 1 0 0 1 1 1v1" />
          </svg>
        </Button>
        <span v-if="s.is_test" class="srow__test" :title="t('sessions.session_list_row.test_title')">{{ t('sessions.session_list_row.test') }}</span>
        <span v-if="s.is_test && s.test_name" class="srow__test-name" :title="s.test_name">{{ shortTestName(s.test_name) }}</span>
        <SessionTags
          :tags="s.tags || []"
          :trace-id="s.trace_id"
          @add="(slug) => emit('add-tag', slug)"
          @remove="(slug) => emit('remove-tag', slug)"
        />
      </div>
    </div>

    <div class="srow__cell srow__repo">
      <template v-if="repo">
        <span class="srow__repo-chip" :title="s.cwd || repo">{{ repo }}</span>
        <span v-if="s.is_multi_repo" class="srow__repo-more" :title="otherRepoTitle(s)">+{{ s.repos.length - 1 }}</span>
      </template>
      <span v-else class="srow__dash" :title="t('sessions.session_list_row.no_repo_title')">-</span>
    </div>

    <div class="srow__cell srow__activity">
      <div class="srow__activity-main">
        <span class="srow__num">{{ s.span_count }}</span> <span class="srow__unit">{{ t('sessions.session_list_row.spans') }}</span>
        <span class="srow__dot">·</span>
        <span class="srow__num">{{ s.file_edits }}</span> <span class="srow__unit">{{ t('sessions.session_list_row.edits') }}</span>
      </div>
      <div v-if="activityMoreLabel(s)" class="srow__activity-more" :title="activityMoreTitle(s)">{{ activityMoreLabel(s) }}</div>
    </div>

    <div class="srow__cell srow__context">
      <SessionContextMeter :s="s" />
    </div>

    <div class="srow__cell srow__elapsed">
      {{ fmtDuration(totalMs(s), 'units') }}
      <template v-if="s.active_work_ms != null">
        <span class="srow__slash">/</span>
        <span
          class="srow__work"
          :title="workTitle"
        >{{ fmtDuration(s.active_work_ms, 'units') }}</span>
      </template>
    </div>

    <div class="srow__cell srow__seen" :title="timeTitle(s)">
      {{ fmtAge(serverAgeMs(s.last_seen, clock), AGO_SESSION) }}
    </div>

    <div class="srow__actions">
      <router-link
        :to="`/live/${s.trace_id}`"
        class="srow__action srow__action--live"
        :title="t('sessions.session_list_row.live_title', { id: shortTraceId(s.trace_id, 12) })"
      >{{ t('sessions.session_list_row.live') }}</router-link>
      <Button
        v-if="s.status !== 'ended'"
        variant="link"
        size="sm"
        class="srow__action focus-visible:outline-2 focus-visible:outline-blue-500"
        :disabled="isClosing"
        :title="t('sessions.session_list_row.close_title', { id: shortTraceId(s.trace_id, 12) })"
        @click.stop="emit('close', s)"
      >{{ isClosing ? t('sessions.session_list_row.closing') : t('common.actions.close') }}</Button>
      <Button
        variant="link"
        size="sm"
        class="srow__action srow__action--danger focus-visible:outline-2 focus-visible:outline-blue-500"
        :disabled="isDeleting"
        :title="t('sessions.session_list_row.delete_title', { id: shortTraceId(s.trace_id, 12) })"
        @click.stop="emit('delete', s)"
      >{{ isDeleting ? t('sessions.session_list_row.deleting') : t('common.actions.delete') }}</Button>
    </div>
  </div>
</template>

<style scoped>
.srow {
  align-items: center;
  border-radius: 0.75rem;
  column-gap: 0.75rem;
  display: grid;
  grid-template-columns: var(--session-cols);
  padding: 0.5625rem 0.875rem;
  position: relative;
  transition: background 0.12s ease;
}
.srow:hover { background: var(--color-surface-2); }
.srow--selected { background: var(--color-blue-50); }
.srow--selected:hover { background: var(--color-blue-50); }

/* A parked agent outranks selection: it is the one row you have to act on. */
.srow--awaiting,
.srow--awaiting:hover {
  background: var(--color-warning-soft);
  box-shadow: inset 3px 0 0 var(--color-danger);
}

.srow__awaiting,
.srow__resumed {
  display: inline-flex;
  align-items: center;
  gap: 0.3rem;
  flex-shrink: 0;
  font-size: 0.625rem;
  font-weight: 700;
  letter-spacing: 0.02em;
  padding: 0.0625rem 0.375rem;
  border-radius: 0.625rem;
}

.srow__awaiting { background: var(--color-red-100); color: var(--color-red-700); }
.srow__resumed { background: var(--color-emerald-100); color: var(--color-emerald-700); }

.srow__awaiting-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-danger);
  animation: srow-blink 1.1s steps(1, end) infinite;
}

@keyframes srow-blink {
  0%, 100% { opacity: 1; }
  50% { opacity: 0.15; }
}

@media (prefers-reduced-motion: reduce) {
  .srow__awaiting-dot { animation: none; }
}
.srow:focus-within { background: var(--color-surface-2); }

.srow__cell { min-width: 0; }
.srow__check { display: flex; }
.srow__icon { display: flex; }

.srow__title {
  color: var(--color-fg);
  display: block;
  font-size: 0.8125rem;
  font-weight: 600;
  line-height: 1.3;
  overflow-wrap: anywhere;
  text-decoration: none;
}
.srow__title-text {
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  display: -webkit-box;
  line-clamp: 2;
  overflow: hidden;
}
.srow__feature {
  align-items: baseline;
  color: var(--color-fg-muted);
  display: flex;
  font-size: 0.6875rem;
  font-weight: 500;
  gap: 0.25rem;
  line-height: 1.25;
  min-width: 0;
}
.srow__feature-text {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.srow__feature-more { color: var(--color-fg-faint); flex-shrink: 0; }
.srow__title:hover { color: var(--color-blue-800); text-decoration: underline; }
.srow__title:focus-visible { outline: 2px solid var(--color-ring); outline-offset: 2px; border-radius: 0.25rem; }
.srow__title-empty { color: var(--color-fg-faint); font-style: italic; font-weight: 400; }

.srow__meta {
  align-items: center;
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
  margin-top: 0.25rem;
  min-width: 0;
}
.srow__status {
  align-items: center;
  display: inline-flex;
  font-size: 0.59375rem;
  font-weight: 700;
  gap: 0.3125rem;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}
.srow__status-dot {
  border-radius: 9999px;
  height: 0.3125rem;
  width: 0.3125rem;
  background: currentColor;
}
.srow__status--working,
.srow__status--idle { color: var(--color-emerald-700); }
.srow__status--working .srow__status-dot { animation: srow-pulse 2s ease-in-out infinite; }
.srow__status--ended,
.srow__status--closed,
.srow__status--inactive { color: var(--color-fg-faint); }
@keyframes srow-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.3; } }
@media (prefers-reduced-motion: reduce) {
  .srow__status--working .srow__status-dot { animation: none; }
}

.srow__id {
  color: var(--color-fg-faint);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.6875rem;
}
.srow__copy {
  align-items: center;
  background: transparent;
  border: 0;
  border-radius: 0.25rem;
  color: var(--color-fg-faint);
  cursor: pointer;
  display: inline-flex;
  height: 1rem;
  justify-content: center;
  opacity: 0;
  padding: 0;
  transition: opacity 0.12s ease, color 0.12s ease;
  width: 1rem;
}
.srow:hover .srow__copy,
.srow:focus-within .srow__copy,
.srow__copy:focus-visible { opacity: 1; }
.srow__copy:hover { color: var(--color-fg-muted); }
.srow__copy:focus-visible { outline: 2px solid var(--color-ring); outline-offset: 1px; }
.srow__copy--done,
.srow__copy--done:hover { color: var(--color-success); opacity: 1; }
.srow__copy svg {
  fill: none;
  height: 0.75rem;
  stroke: currentColor;
  stroke-linecap: round;
  stroke-linejoin: round;
  stroke-width: 1.4;
  width: 0.75rem;
}
@media (hover: none) {
  .srow__copy { opacity: 1; }
}

.srow__test {
  background: var(--color-amber-100);
  border-radius: 0.25rem;
  color: var(--color-amber-700);
  font-size: 0.59375rem;
  font-weight: 700;
  letter-spacing: 0.05em;
  padding: 0.0625rem 0.3125rem;
  text-transform: uppercase;
}
.srow__test-name {
  color: var(--color-fg-subtle);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.625rem;
  max-width: 12rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.srow__repo { display: flex; align-items: center; gap: 0.25rem; }
.srow__repo-chip {
  background: var(--color-surface-2);
  border-radius: 0.375rem;
  color: var(--color-fg-muted);
  font-size: 0.6875rem;
  max-width: 100%;
  overflow: hidden;
  padding: 0.125rem 0.4375rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.srow__repo-more { color: var(--color-fg-faint); cursor: help; font-size: 0.6875rem; }
.srow__dash { color: var(--color-fg-faint); font-size: 0.75rem; }

.srow__activity-main { font-size: 0.75rem; white-space: nowrap; }
.srow__num { color: var(--color-fg); font-variant-numeric: tabular-nums; font-weight: 600; }
.srow__unit { color: var(--color-fg-faint); }
.srow__dot { color: var(--color-border-strong); padding: 0 0.125rem; }
.srow__activity-more {
  color: var(--color-fg-faint);
  cursor: help;
  font-size: 0.6875rem;
  margin-top: 0.125rem;
}

/* A months-long session can print "2d11h50m28s / 34m2s"; clip rather than let
 * it bleed into Last seen, which reads as two columns fused into one. */
.srow__elapsed {
  color: var(--color-fg-muted);
  font-size: 0.75rem;
  font-variant-numeric: tabular-nums;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.srow__slash { color: var(--color-border-strong); }
.srow__work { color: var(--color-fg-faint); cursor: help; }
.srow__seen {
  color: var(--color-fg-faint);
  font-size: 0.75rem;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Actions ride above the two right-hand columns rather than claiming a track
 * of their own: at 1440px those 210px would otherwise be permanently reserved
 * for controls that are only relevant to the one row under the pointer. */
.srow__actions {
  align-items: center;
  background: linear-gradient(to right, transparent, var(--color-surface-2) 12%);
  border-radius: 0.75rem;
  bottom: 0;
  display: flex;
  gap: 0.75rem;
  justify-content: flex-end;
  opacity: 0;
  padding: 0 0.875rem 0 2.5rem;
  pointer-events: none;
  position: absolute;
  right: 0;
  top: 0;
  transition: opacity 0.12s ease;
}
.srow:hover .srow__actions,
.srow:focus-within .srow__actions { opacity: 1; pointer-events: auto; }
.srow--selected .srow__actions { background: linear-gradient(to right, transparent, var(--color-blue-50) 12%); }
@media (hover: none) {
  /* Touch pointers can't reveal on hover — keep the actions permanently on. */
  .srow__actions { opacity: 1; pointer-events: auto; }
}

.srow__action {
  background: transparent;
  border: 0;
  color: var(--color-fg-muted);
  cursor: pointer;
  font-size: 0.75rem;
  font-weight: 500;
  padding: 0;
  text-decoration: none;
  white-space: nowrap;
}
.srow__action:hover:not(:disabled) { color: var(--color-fg); text-decoration: underline; }
.srow__action:disabled { cursor: wait; opacity: 0.5; }
.srow__action:focus-visible { outline: 2px solid var(--color-ring); outline-offset: 2px; border-radius: 0.25rem; }
.srow__action--live { color: var(--color-emerald-700); }
.srow__action--live:hover { color: var(--color-emerald-600); }
.srow__action--danger { color: var(--color-red-600); }
.srow__action--danger:hover:not(:disabled) { color: var(--color-red-700); }
</style>

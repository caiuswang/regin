<script setup>
// Phone rendering of a session. Same facts and the same visual language as
// SessionListRow, restacked: an 8-column grid can't survive 390px, so the
// identity line leads and the metrics become a two-column definition list.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { shortTraceId } from '../../utils/traceFormatters.js'
import { sessionLivenessWithClock, serverAgeMs } from '../../utils/sessionActivity.js'
import { AGO_SESSION, fmtAge, fmtDuration } from '../../utils/time.js'
import { statusOfRow, statusLabel as labelOf } from '../../utils/sessionStatus.js'
import {
  featureLine, featureListTitle, featureMoreLabel, primaryRepo,
  rowTitle, rowTitleFull, timeTitle, totalMs,
} from '../../utils/sessionRowFormat.js'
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
  clock: { type: Object, default: null },
})

const emit = defineEmits(['toggle', 'delete', 'close', 'add-tag', 'remove-tag'])
const { t } = useI18n()

// Mirrors SessionListRow: the phone list has to answer "which one needs me"
// too, and it is the only surface once the blocker sheet is swiped away.
const { awaitingTraceIds, resumedTraceId, waitedForTrace } = useNotificationCenter()
const awaiting = computed(() => awaitingTraceIds.value.has(props.s.trace_id))
const resumed = computed(() => resumedTraceId.value === props.s.trace_id)

const liveness = computed(() => sessionLivenessWithClock(props.s, props.clock))
const status = computed(() => statusOfRow(props.s, liveness.value))
const statusLabel = computed(() => labelOf(status.value))
const repo = computed(() => primaryRepo(props.s))
</script>

<template>
  <li class="scard" :class="{ 'scard--selected': selected, 'scard--awaiting': awaiting }">
    <span v-if="awaiting" class="scard__awaiting">
      <span class="scard__awaiting-dot" aria-hidden="true"></span>
      {{ t('sessions.session_card.awaiting', { wait: waitedForTrace(s.trace_id) }) }}
    </span>
    <span v-else-if="resumed" class="scard__resumed">{{ t('sessions.session_card.resumed') }}</span>

    <div class="scard__head">
      <Checkbox
        class="scard__check"
        :model-value="selected"
        @update:model-value="(v, mods) => emit('toggle', v, Boolean(mods?.shiftKey))"
        :aria-label="t('sessions.session_card.select', { id: shortTraceId(s.trace_id) })"
      />
      <SessionAgentIcon :s="s" size="sm" />
      <div class="scard__ident">
        <div v-if="featureLine(s)" class="scard__feature" data-testid="session-feature-line" :title="featureListTitle(s)">
          <span class="scard__feature-text">{{ featureLine(s) }}</span>
          <span v-if="featureMoreLabel(s)" class="scard__feature-more">{{ featureMoreLabel(s) }}</span>
        </div>
        <router-link :to="`/trace/sessions/${s.trace_id}`" class="scard__title focus-visible:outline-2 focus-visible:outline-blue-500" :title="rowTitleFull(s)">
          <span v-if="rowTitle(s)" class="scard__title-text">{{ rowTitle(s) }}</span>
          <span v-else class="scard__title-empty">{{ t('sessions.session_card.no_prompt') }}</span>
        </router-link>
      </div>
    </div>

    <div class="scard__meta">
      <span class="scard__status" :class="`scard__status--${status}`">
        <span class="scard__dot" aria-hidden="true"></span>
        {{ statusLabel }}
      </span>
      <code class="scard__id">{{ shortTraceId(s.trace_id, 12) }}…</code>
      <span v-if="s.is_test" class="scard__test">{{ t('sessions.session_card.test') }}</span>
      <span v-if="repo" class="scard__repo">{{ repo }}</span>
    </div>

    <SessionTags
      class="scard__tags"
      :tags="s.tags || []"
      :trace-id="s.trace_id"
      @add="(slug) => emit('add-tag', slug)"
      @remove="(slug) => emit('remove-tag', slug)"
    />

    <dl class="scard__stats">
      <div><dt>{{ t('sessions.session_card.activity') }}</dt><dd>{{ t('sessions.session_card.activity_value', { spans: s.span_count, edits: s.file_edits }) }}</dd></div>
      <div><dt>{{ t('sessions.session_card.elapsed') }}</dt><dd>{{ fmtDuration(totalMs(s), 'units') }}<template v-if="s.active_work_ms != null"> / {{ fmtDuration(s.active_work_ms, 'units') }}</template></dd></div>
      <div><dt>{{ t('sessions.session_card.context') }}</dt><dd><SessionContextMeter :s="s" /></dd></div>
      <div><dt>{{ t('sessions.session_card.last_seen') }}</dt><dd :title="timeTitle(s)">{{ fmtAge(serverAgeMs(s.last_seen, clock), AGO_SESSION) }}</dd></div>
    </dl>

    <div class="scard__actions">
      <!-- A plain <router-link>, not <Button as="router-link">: Reka's
           Primitive renders the `as` string as a raw element, so the string
           form emits a literal <router-link> tag with no href. -->
      <router-link
        :to="`/live/${s.trace_id}`"
        class="scard__action scard__action--live focus-visible:outline-2 focus-visible:outline-blue-500"
      >{{ t('sessions.session_card.live') }}</router-link>
      <Button
        v-if="s.status !== 'ended'"
        variant="link"
        size="sm"
        class="scard__action focus-visible:outline-2 focus-visible:outline-blue-500"
        :disabled="isClosing"
        @click="emit('close', s)"
      >{{ isClosing ? t('sessions.session_card.closing') : t('common.actions.close') }}</Button>
      <Button
        variant="link"
        size="sm"
        class="scard__action scard__action--danger focus-visible:outline-2 focus-visible:outline-blue-500"
        :disabled="isDeleting"
        @click="emit('delete', s)"
      >{{ isDeleting ? t('sessions.session_card.deleting') : t('common.actions.delete') }}</Button>
    </div>
  </li>
</template>

<style scoped>
.scard {
  border-bottom: 1px solid var(--color-border-subtle);
  padding: 0.875rem;
}
.scard--selected { background: var(--color-blue-50); }

/* A parked agent outranks selection: it is the one card you have to act on. */
.scard--awaiting {
  background: var(--color-warning-soft);
  border-color: var(--color-red-300);
  box-shadow: inset 3px 0 0 var(--color-danger);
}

.scard__awaiting,
.scard__resumed {
  align-self: flex-start;
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  font-size: 0.6875rem;
  font-weight: 700;
  padding: 0.25rem 0.625rem;
  border-radius: 999px;
}

.scard__awaiting { background: var(--color-red-100); color: var(--color-red-700); }
.scard__resumed { background: var(--color-emerald-100); color: var(--color-emerald-700); }

.scard__awaiting-dot {
  width: 6px;
  height: 6px;
  border-radius: 50%;
  background: var(--color-danger);
  animation: scard-pulse 1.8s ease-out infinite;
}

@keyframes scard-pulse {
  0% { box-shadow: 0 0 0 0 rgb(220 38 38 / 50%); }
  70% { box-shadow: 0 0 0 8px rgb(220 38 38 / 0%); }
  100% { box-shadow: 0 0 0 0 rgb(220 38 38 / 0%); }
}

@media (prefers-reduced-motion: reduce) {
  .scard__awaiting-dot { animation: none; }
}
.scard__head {
  align-items: flex-start;
  display: flex;
  gap: 0.5rem;
}
.scard__check { flex: 0 0 auto; margin-top: 0.125rem; }
.scard__ident { flex: 1 1 auto; min-width: 0; }
.scard__title {
  color: var(--color-fg);
  display: block;
  font-size: 0.8125rem;
  font-weight: 600;
  line-height: 1.3;
  overflow-wrap: anywhere;
  text-decoration: none;
}
.scard__title-text {
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  display: -webkit-box;
  line-clamp: 2;
  overflow: hidden;
}
.scard__feature {
  color: var(--color-fg-muted);
  display: flex;
  font-size: 0.6875rem;
  font-weight: 500;
  gap: 0.25rem;
  line-height: 1.25;
  min-width: 0;
}
.scard__feature-text { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.scard__feature-more { color: var(--color-fg-faint); flex-shrink: 0; }
.scard__title-empty { color: var(--color-fg-faint); font-style: italic; font-weight: 400; }

.scard__meta {
  align-items: center;
  display: flex;
  flex-wrap: wrap;
  gap: 0.375rem;
  margin-top: 0.4375rem;
}
.scard__status {
  align-items: center;
  display: inline-flex;
  font-size: 0.59375rem;
  font-weight: 700;
  gap: 0.3125rem;
  letter-spacing: 0.07em;
  text-transform: uppercase;
}
.scard__dot { background: currentColor; border-radius: 9999px; height: 0.3125rem; width: 0.3125rem; }
.scard__status--working,
.scard__status--idle { color: var(--color-emerald-700); }
.scard__status--inactive,
.scard__status--ended,
.scard__status--closed { color: var(--color-fg-faint); }
.scard__id {
  color: var(--color-fg-faint);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 0.6875rem;
}
.scard__test {
  background: var(--color-amber-100);
  border-radius: 0.25rem;
  color: var(--color-amber-700);
  font-size: 0.59375rem;
  font-weight: 700;
  padding: 0.0625rem 0.3125rem;
  text-transform: uppercase;
}
.scard__repo {
  background: var(--color-surface-2);
  border-radius: 0.375rem;
  color: var(--color-fg-muted);
  font-size: 0.6875rem;
  max-width: 100%;
  overflow: hidden;
  padding: 0.0625rem 0.4375rem;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.scard__tags { margin-top: 0.4375rem; }

.scard__stats {
  display: grid;
  gap: 0.375rem 0.75rem;
  grid-template-columns: 1fr 1fr;
  margin-top: 0.625rem;
}
.scard__stats dt {
  color: var(--color-fg-faint);
  font-size: 0.625rem;
  letter-spacing: 0.05em;
  text-transform: uppercase;
}
.scard__stats dd {
  color: var(--color-fg-muted);
  font-size: 0.75rem;
  margin: 0.0625rem 0 0;
  overflow-wrap: anywhere;
}

.scard__actions {
  display: flex;
  gap: 1rem;
  justify-content: flex-end;
  margin-top: 0.75rem;
}
.scard__action {
  color: var(--color-fg-muted);
  font-size: 0.75rem;
  font-weight: 500;
  text-decoration: none;
}
.scard__action--live { color: var(--color-emerald-700); }
.scard__action--danger { color: var(--color-red-600); }
</style>

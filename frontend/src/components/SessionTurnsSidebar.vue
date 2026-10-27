<script setup>
// Per-API-call "Turns" panel, extracted from SessionTraceView: a collapsible
// list of turn rows (clock, duration, consumption bar, fresh-in/out tokens,
// ctx%, effort), each expandable to a per-span drill-down + token breakdown.
//
// Purely presentational: the parent still owns turn data, selection, scroll
// sync, and lazy loading. This component renders + emits intent
// (load / toggle-collapsed / toggle-expanded / select-turn / select-span-ref /
// store-row) so none of the coupled selection/scroll logic moves.
import { fmtTokens } from '../utils/traceFormatters.js'
import { barColor, toolBadgeColor } from '../utils/spanColors.js'
import { useI18n } from 'vue-i18n'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import { fmtDuration, fmtLocalDateTime } from '../utils/time.js'

const props = defineProps({
  turns: { type: Array, default: null },
  turnsCollapsed: { type: Boolean, default: false },
  turnsStale: { type: Boolean, default: false },
  turnsLoading: { type: Boolean, default: false },
  selectedTurnUuid: { type: [String, null], default: null },
  expandedTurnUuid: { type: [String, null], default: null },
  selectedSpan: { type: Object, default: null },
  maxTurnConsumption: { type: Number, default: 0 },
})

defineEmits(['load', 'toggle-collapsed', 'toggle-expanded', 'select-turn', 'select-span-ref', 'store-row'])
const { t } = useI18n()

// Local clock/duration formatters — exact copies of SessionTraceView's (its
// traceFormatters siblings behave differently; see that file's note).
function fmtLocalClock(iso) {
  if (!iso) return ''
  const d = new Date(iso)
  const hh = String(d.getHours()).padStart(2, '0')
  const mm = String(d.getMinutes()).padStart(2, '0')
  const ss = String(d.getSeconds()).padStart(2, '0')
  return `${hh}:${mm}:${ss}`
}
// Fresh (newly-billed) input this turn = input + cache_creation; cache_read
// replays are ~10% price and dominate context_used, so they're excluded here.
function turnFreshInTokens(turn) {
  if (!turn) return 0
  return (turn.input_tokens || 0) + (turn.cache_creation_tokens || 0)
}

function turnConsumptionPct(turn) {
  const max = props.maxTurnConsumption
  if (!max || max <= 0) return 0
  const c = turnFreshInTokens(turn) + (turn.output_tokens || 0)
  return Math.max(0, Math.min(100, (c / max) * 100))
}

function turnCtxClass(pct) {
  if (pct == null) return 'bg-gray-200'
  if (pct >= 80) return 'bg-red-500'
  if (pct >= 50) return 'bg-amber-500'
  return 'bg-green-500'
}
</script>

<template>
  <Card class="mt-4">
    <div class="flex items-center justify-between mb-2">
      <button
        v-if="turns != null"
        type="button"
        class="flex items-center gap-1.5 text-sm font-semibold text-slate-700 hover:text-slate-900 focus-visible:outline-2 focus-visible:outline-blue-500"
        :title="turnsCollapsed
          ? (turnsStale ? t('sessions.session_turns_sidebar.expand_refresh_title') : t('sessions.session_turns_sidebar.expand_title'))
          : t('sessions.session_turns_sidebar.collapse_title')"
        @click="$emit('toggle-collapsed')"
      >
        <span class="inline-block w-3 text-xs text-slate-400">{{ turnsCollapsed ? '▸' : '▾' }}</span>
        {{ t('sessions.session_turns_sidebar.title') }}
        <span
          v-if="turnsCollapsed && turnsStale"
          class="text-[10px] text-amber-600 font-normal"
          :title="t('sessions.session_turns_sidebar.stale_title')"
        >{{ t('sessions.session_turns_sidebar.stale') }}</span>
      </button>
      <h2 v-else class="text-sm font-semibold text-slate-700">{{ t('sessions.session_turns_sidebar.title') }}</h2>
      <Button
        v-if="turns == null"
        variant="link"
        size="sm"
        :disabled="turnsLoading"
        @click="$emit('load')"
      >{{ turnsLoading ? t('sessions.session_turns_sidebar.loading') : t('sessions.session_turns_sidebar.load') }}</Button>
      <span v-else class="text-xs text-gray-400">
        {{ turnsLoading ? t('sessions.session_turns_sidebar.loading') : t('sessions.session_turns_sidebar.count', { n: turns.length }) }}
      </span>
    </div>
    <p v-if="turns == null && !turnsLoading" class="text-xs text-gray-500">
      {{ t('sessions.session_turns_sidebar.hint') }}
    </p>
    <div v-else-if="turns && turns.length === 0 && !turnsCollapsed" class="text-xs text-gray-500">
      {{ t('sessions.session_turns_sidebar.empty') }}
    </div>
    <ul v-else-if="turns && !turnsCollapsed" class="divide-y divide-gray-100">
      <li
        v-for="(turn, i) in turns"
        :key="turn.turn_uuid"
        :ref="(el) => $emit('store-row', turn.turn_uuid, el)"
        class="py-1.5 cursor-pointer"
        :class="[
          selectedTurnUuid === turn.turn_uuid
            ? 'bg-indigo-50 -mx-2 px-2 rounded'
            : 'hover:bg-gray-50 -mx-2 px-2 rounded',
        ]"
        @click="$emit('select-turn', turn.turn_uuid)"
      >
        <!-- Row 1: index · clock · duration · per-turn consumption bar+numbers · ctx% tag -->
        <div class="flex items-center gap-2 text-[11px] font-mono leading-tight">
          <span class="text-gray-400 w-6 text-right shrink-0">#{{ turn.turn_index }}</span>
          <span class="text-gray-600 shrink-0"
                :title="fmtLocalDateTime(turn.timestamp)">{{ fmtLocalClock(turn.timestamp) }}</span>
          <span class="text-gray-400 shrink-0 w-10 text-right"
                :title="t('sessions.session_turns_sidebar.duration_title')">
            {{ turn.duration_ms != null ? fmtDuration(turn.duration_ms, 'units') : '—' }}
          </span>
          <span class="relative h-1.5 flex-1 bg-gray-100 rounded-sm overflow-hidden min-w-[2rem]"
                :title="t('sessions.session_turns_sidebar.bar_title')">
            <span
              class="absolute inset-y-0 left-0 rounded-sm bg-indigo-500"
              :style="{ width: turnConsumptionPct(turn) + '%' }"
            ></span>
          </span>
          <span class="text-gray-700 font-medium shrink-0 text-right tabular-nums"
                :title="t('sessions.session_turns_sidebar.fresh_in_title')">
            ↑{{ fmtTokens(turnFreshInTokens(turn)) }}
          </span>
          <span class="text-gray-700 font-medium shrink-0 text-right tabular-nums"
                :title="t('sessions.session_turns_sidebar.output_title')">
            ↓{{ fmtTokens(turn.output_tokens) }}
          </span>
          <span v-if="turn.ctx_pct != null"
                class="shrink-0 inline-flex items-center px-1 rounded text-[10px] gap-0.5"
                :class="turn.is_server_side
                          ? 'bg-slate-200 text-slate-700 ring-1 ring-dashed ring-slate-400'
                          : turnCtxClass(turn.ctx_pct) + ' text-white'"
                :title="turn.is_server_side
                          ? t('sessions.session_turns_sidebar.server_side_title', { tokens: fmtTokens(turn.context_used_tokens) })
                          : t('sessions.session_turns_sidebar.ctx_pct_title', { tokens: fmtTokens(turn.context_used_tokens) })">
            <span v-if="turn.is_server_side" class="text-[9px] uppercase tracking-tight">{{ t('sessions.session_turns_sidebar.sub') }}</span>
            {{ Math.round(turn.ctx_pct) }}%
          </span>
          <span v-if="turn.effort_level"
                class="shrink-0 inline-flex items-center px-1 rounded text-[10px] bg-violet-100 text-violet-700"
                :title="t('sessions.session_turns_sidebar.effort_title', { level: turn.effort_level })">
            {{ turn.effort_level }}
          </span>
          <button
            type="button"
            class="text-slate-300 hover:text-slate-700 shrink-0 w-4 text-xs focus-visible:outline-2 focus-visible:outline-blue-500"
            :aria-label="expandedTurnUuid === turn.turn_uuid ? t('sessions.session_turns_sidebar.collapse_details_aria') : t('sessions.session_turns_sidebar.expand_details_aria')"
            :title="expandedTurnUuid === turn.turn_uuid ? t('sessions.session_turns_sidebar.collapse') : t('sessions.session_turns_sidebar.breakdown_title')"
            @click.stop="$emit('toggle-expanded', turn.turn_uuid)"
          >{{ expandedTurnUuid === turn.turn_uuid ? '−' : '+' }}</button>
        </div>
        <!-- Row 2: tool summary — chips colored to match tree view. -->
        <div v-if="turn.tool_summary && turn.tool_summary.length"
             class="flex flex-wrap gap-1 mt-1 pl-8 text-[10px] leading-none">
          <span
            v-for="ts in turn.tool_summary"
            :key="ts.name"
            class="inline-flex items-center gap-0.5 px-1 py-0.5 rounded text-white/95"
            :class="toolBadgeColor(ts.name)"
          >{{ ts.name }}<span v-if="ts.count > 1" class="opacity-75">×{{ ts.count }}</span></span>
          <span v-if="turn.span_count === 0" class="text-gray-400 italic">{{ t('sessions.session_turns_sidebar.no_spans') }}</span>
        </div>
        <div v-else-if="turn.span_count === 0"
             class="mt-1 pl-8 text-[10px] text-gray-400 italic leading-none">
          {{ t('sessions.session_turns_sidebar.no_spans') }}
        </div>
        <!-- Drill-down: every span in this turn, labeled + clickable. -->
        <div v-if="expandedTurnUuid === turn.turn_uuid && turn.span_refs && turn.span_refs.length"
             class="mt-1.5 ml-8 border-l border-gray-200 pl-2 space-y-0.5">
          <div
            v-for="sr in turn.span_refs"
            :key="sr.span_id"
            class="flex items-center gap-2 text-[10px] cursor-pointer hover:bg-white py-0.5 -mx-1 px-1 rounded"
            :class="selectedSpan && selectedSpan.span_id === sr.span_id ? 'bg-white ring-1 ring-indigo-300' : ''"
            @click.stop="$emit('select-span-ref', sr)"
          >
            <span
              class="inline-block w-1.5 h-1.5 rounded-full shrink-0"
              :class="barColor(sr.name)"
            ></span>
            <span class="text-gray-700 truncate flex-1">{{ sr.tool_name || sr.name }}</span>
            <span class="text-gray-400 shrink-0 font-mono">{{ fmtLocalClock(sr.start_time) }}</span>
          </div>
        </div>
        <!-- Row 3 (expanded): full token breakdown the top row elides. -->
        <div v-if="expandedTurnUuid === turn.turn_uuid"
             class="mt-1.5 ml-8 text-[10px] text-gray-500 font-mono grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-2">
          <div :title="t('sessions.session_turns_sidebar.breakdown.in_title')">
            <span class="text-gray-400">{{ t('sessions.session_turns_sidebar.breakdown.in') }}</span> {{ fmtTokens(turn.input_tokens) }}</div>
          <div :title="t('sessions.session_turns_sidebar.breakdown.cw_title')">
            <span class="text-gray-400">{{ t('sessions.session_turns_sidebar.breakdown.cw') }}</span> {{ fmtTokens(turn.cache_creation_tokens) }}</div>
          <div :title="t('sessions.session_turns_sidebar.breakdown.out_title')">
            <span class="text-gray-400">{{ t('sessions.session_turns_sidebar.breakdown.out') }}</span> {{ fmtTokens(turn.output_tokens) }}</div>
          <div :title="t('sessions.session_turns_sidebar.breakdown.cr_title')">
            <span class="text-gray-400">{{ t('sessions.session_turns_sidebar.breakdown.cr') }}</span> {{ fmtTokens(turn.cache_read_tokens) }}</div>
          <div :title="t('sessions.session_turns_sidebar.breakdown.ctx_title')">
            <span class="text-gray-400">{{ t('sessions.session_turns_sidebar.breakdown.ctx') }}</span> {{ fmtTokens(turn.context_used_tokens) }}</div>
        </div>
      </li>
    </ul>
  </Card>
</template>

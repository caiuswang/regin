<script setup>
import { computed, watch, nextTick, onUnmounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { fmtDuration } from '../../utils/time.js'
import { fmtTime, fmtTokens, fmtCost, fmtModel, truncate } from '../../utils/traceFormatters.js'
import { useStickyMaxHeight } from '../../composables/useStickyMaxHeight.js'
import { useConversationRail } from '../../composables/useConversationRail.js'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import ConversationTurnFlyout from './ConversationTurnFlyout.vue'
import ConversationTurnMeta from './ConversationTurnMeta.vue'

// Left-rail table of contents for the conversation spine. Two modes:
//   • regular session → a flat list of turns (prompt previews + token meta)
//   • workflow run     → phase sections, each listing its agents under a rail
// Selection is delegated upward (`select-turn` / `select-workflow-row`) because
// the scroll targets (promptRefs / spanRefs) live in the orchestrator; the rail
// owns only its own scroll position (`tocScrollEl`) and the active-turn
// auto-follow (`turnTocRefs` + the activeTurnIdx watcher are rail-local).
const props = defineProps({
  isWorkflow: { type: Boolean, default: false },
  hasPhaseSpans: { type: Boolean, default: false },
  phaseItems: { type: Array, default: () => [] },
  phasePlan: { type: Array, default: () => [] },
  turnItems: { type: Array, default: () => [] },
  selectedSpan: { type: Object, default: null },
  contextWindowTokens: { type: Number, default: null },
  // Which prompt groups the feed currently has unfolded — the hover detail
  // reports it, and only the feed knows.
  expandedPromptIds: { type: Object, default: () => new Set() },
})
const emit = defineEmits(['select-turn', 'select-workflow-row', 'jump-live'])
const { t } = useI18n()

// `autoFolded` (the viewport, not the user, forcing the mini form) comes from
// the composable so the chevron and the `T` shortcut share one guard.
const {
  railMini, autoFolded, effectiveWidth, toggleRailCollapsed,
  onRailResizeStart, onRailResizeKey,
} = useConversationRail()

// The Turns TOC rail is `position: sticky`. useStickyMaxHeight keeps its
// max-height fitted to the viewport in both natural and stuck positions.
const turnsAsideEl = ref(null)
const { maxH: turnsMaxH } = useStickyMaxHeight(turnsAsideEl)

// TOC scroll region + one ref per turn card (active-turn auto-follow).
const tocScrollEl = ref(null)
const turnTocRefs = new Map()

// Consumption bars are scaled within the rail rather than against a
// session-wide constant: the rail's job is "which of these turns was the
// expensive one", and a session-wide max would flatten every bar in a session
// that has one runaway turn outside the loaded window.
const maxTurnConsumption = computed(() => Math.max(
  0,
  ...props.turnItems.map(t => (t.turnAgg?.inputTokens || 0) + (t.turnAgg?.outputTokens || 0)),
))
function turnConsumptionPct(item) {
  const max = maxTurnConsumption.value
  if (!max) return 0
  const c = (item.turnAgg?.inputTokens || 0) + (item.turnAgg?.outputTokens || 0)
  return Math.round(Math.max(0, Math.min(100, (c / max) * 100)))
}

// Active turn = the turn whose [start, end] window contains the parent's
// `selectedSpan`. Falls back to a direct prompt-id match.
const activeTurnIdx = computed(() => {
  if (!props.selectedSpan || !props.turnItems.length) return -1
  const direct = props.turnItems.findIndex(t => t.promptSpanId === props.selectedSpan.span_id)
  if (direct >= 0) return direct
  const ts = props.selectedSpan.start_time
    ? new Date(props.selectedSpan.start_time).getTime() : null
  if (ts == null) return -1
  for (let i = 0; i < props.turnItems.length; i++) {
    const item = props.turnItems[i]
    if (ts >= item.startMs && ts <= item.endMs) return i
  }
  return -1
})

// Keep the active turn visible inside the TOC's own scroll region. Uses
// `block: 'nearest'` so we only nudge when the highlighted card is off-screen —
// the user's manual scroll position is preserved while browsing.
watch(activeTurnIdx, async (idx) => {
  if (idx < 0) return
  await nextTick()
  const item = props.turnItems[idx]
  if (!item) return
  const el = turnTocRefs.get(item.promptSpanId)
  if (el && typeof el.scrollIntoView === 'function') {
    el.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
  }
})

// Secondary counts for the hover surfaces (flyout + the expanded card's
// reveal row). Kept out of turnItems' hot path: nothing renders these until a
// pointer lands on a row.
function turnMetrics(item) {
  const agg = item.turnAgg || {}
  const tools = item.toolCounts || {}
  const used = agg.lastTurn?.context_used_tokens
  return {
    spans: item.spanCount || 0,
    tools: (tools.tool || 0) + (tools.skill || 0) + (tools.edit || 0),
    agents: tools.agent || 0,
    inputTokens: agg.inputTokens || 0,
    outputTokens: agg.outputTokens || 0,
    costUsd: agg.costUsd ?? null,
    ctxPct: used && props.contextWindowTokens
      ? Math.round(Math.min(100, (used / props.contextWindowTokens) * 100))
      : null,
  }
}

// Hover state. `hoveredId` reveals the extra metadata row inside an expanded
// card; `flyoutId` opens the fixed-position card beside a mini chip.
const hoveredId = ref('')
const flyoutId = ref('')
const flyoutAnchor = ref(null)
const miniRefs = new Map()

const flyoutItem = computed(() => (flyoutId.value
  ? props.turnItems.find(t => t.promptSpanId === flyoutId.value) || null
  : null))

function rectOf(el) {
  const r = el.getBoundingClientRect()
  return { top: r.top, left: r.left, right: r.right, bottom: r.bottom }
}

function openFlyout(item) {
  const el = miniRefs.get(item.promptSpanId)
  if (!el) return
  flyoutId.value = item.promptSpanId
  flyoutAnchor.value = rectOf(el)
}

function closeFlyout() {
  flyoutId.value = ''
  flyoutAnchor.value = null
}

// A fixed popover measured once at open detaches from its anchor the moment
// anything scrolls — including the rail's OWN list, which is why this listens
// in the capture phase. Re-anchor while the chip is still inside the list's
// box, drop the card once it scrolls out of it.
function reanchorFlyout() {
  const el = miniRefs.get(flyoutId.value)
  if (!el) { closeFlyout(); return }
  const r = rectOf(el)
  const box = tocScrollEl.value?.getBoundingClientRect()
  if (box && (r.bottom < box.top || r.top > box.bottom)) { closeFlyout(); return }
  flyoutAnchor.value = r
}

function trackFlyout(on) {
  const fn = on ? window.addEventListener : window.removeEventListener
  fn.call(window, 'scroll', reanchorFlyout, true)
  fn.call(window, 'resize', reanchorFlyout)
}
watch(() => !!flyoutId.value, trackFlyout)
onUnmounted(() => trackFlyout(false))

// Snap the rail to its bottom, then ask the orchestrator to jump the chat.
function jumpToLive() {
  if (tocScrollEl.value) tocScrollEl.value.scrollTop = tocScrollEl.value.scrollHeight
  emit('jump-live')
}
</script>

<template>
  <!-- Flex column so the items area scrolls *inside* the aside while the
       header and "Jump to live" footer stay pinned. -->
  <aside
    ref="turnsAsideEl"
    class="toc-rail hidden lg:flex shrink-0 sticky self-start flex-col"
    data-testid="conversation-toc"
    :style="{
      width: effectiveWidth + 'px',
      top: 'calc(var(--regin-trace-header-h, 5rem) + 0.5rem)',
      maxHeight: turnsMaxH || 'calc(100vh - var(--regin-trace-header-h, 5rem) - 2rem)',
    }"
  >
    <!-- Drag handle on the rail's right edge (in the gutter). A <button> so
         it's keyboard focusable (arrow keys resize). -->
    <button
      v-if="!railMini"
      type="button"
      class="absolute top-0 -right-1.5 w-3 h-full p-0 bg-transparent border-0 cursor-col-resize group z-10 select-none focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-400 rounded"
      :title="t('sessions.conversation_toc.resize_title')"
      :aria-label="t('sessions.conversation_toc.resize_aria')"
      @mousedown="onRailResizeStart"
      @keydown="onRailResizeKey"
    >
      <span class="block mx-auto w-px h-full bg-slate-200 group-hover:bg-blue-400 transition-colors"></span>
    </button>
    <div class="flex items-center gap-[7px] mb-2.5 shrink-0" :class="railMini ? 'justify-center' : ''">
      <template v-if="!railMini">
        <h3 class="text-[10px] uppercase tracking-[0.08em] text-slate-400 font-semibold">{{ isWorkflow ? t('sessions.conversation_toc.phases') : t('sessions.conversation_toc.turns') }}</h3>
        <span class="text-[10px] font-bold text-slate-500 bg-slate-100 rounded-md px-1.5 tabular-nums">{{ isWorkflow ? (hasPhaseSpans ? phaseItems.length : (phasePlan.length || phaseItems.length)) : turnItems.length }}</span>
      </template>
      <Button
        variant="ghost"
        size="icon"
        class="shrink-0 w-[26px] h-[26px] rounded-lg text-slate-400"
        :class="{ 'ml-auto': !railMini }"
        :disabled="autoFolded"
        :title="autoFolded ? t('sessions.conversation_toc.too_narrow')
          : railMini ? t('sessions.conversation_toc.show_turns_key') : t('sessions.conversation_toc.collapse_turns_key')"
        :aria-label="railMini ? t('sessions.conversation_toc.show_turns') : t('sessions.conversation_toc.collapse_turns')"
        :aria-expanded="!railMini"
        data-testid="toc-rail-toggle"
        @click="toggleRailCollapsed"
      ><Icon :name="railMini ? 'chevron-right' : 'chevron-left'" :size="14" /></Button>
    </div>
    <!-- Mini rail: numbered chips only; the detail lives in the hover flyout. -->
    <div
      v-if="railMini"
      ref="tocScrollEl"
      class="flex-1 min-h-0 overflow-y-auto overflow-x-hidden [scrollbar-width:none] [overscroll-behavior:contain]"
    >
      <template v-if="isWorkflow">
      <button
        v-for="p in phaseItems"
        :key="p.phaseSpanId"
        type="button"
        class="mb-0.5 flex w-full cursor-pointer flex-col items-center gap-1 rounded-[10px] border-0 bg-transparent py-[5px] transition-colors hover:bg-slate-50"
        :aria-label="p.title"
        :title="p.title"
        @click="$emit('select-workflow-row', p.phaseSpanId)"
      >
        <span
          class="inline-flex h-6 w-6 items-center justify-center rounded-lg text-[10.5px] font-bold tabular-nums"
          :class="p.complete ? 'bg-emerald-100 text-emerald-700' : 'bg-slate-100 text-slate-500'"
        >{{ p.index }}</span>
      </button>
      </template>
      <template v-else>
      <button
        v-for="item in turnItems"
        :key="item.promptSpanId"
        :ref="(el) => { if (el) { miniRefs.set(item.promptSpanId, el); turnTocRefs.set(item.promptSpanId, el) } else miniRefs.delete(item.promptSpanId) }"
        type="button"
        class="mb-0.5 flex w-full cursor-pointer flex-col items-center gap-1 rounded-[10px] border-0 py-[5px] transition-colors focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="activeTurnIdx === item.idx ? 'bg-slate-100' : 'bg-transparent hover:bg-slate-50'"
        :aria-label="t('sessions.conversation_toc.turn_aria', { n: item.idx + 1 })"
        data-testid="toc-mini-chip"
        @click="$emit('select-turn', item)"
        @mouseenter="openFlyout(item)"
        @mouseleave="closeFlyout"
        @focus="openFlyout(item)"
        @blur="closeFlyout"
      >
        <span
          class="inline-flex h-6 w-6 items-center justify-center rounded-lg text-[10.5px] font-bold tabular-nums"
          :class="activeTurnIdx === item.idx ? 'bg-purple-600 text-white' : 'bg-purple-100 text-purple-700'"
        >{{ item.idx + 1 }}</span>
        <span
          class="h-[3px] w-3.5 rounded-full opacity-60"
          :class="turnConsumptionPct(item) > 66 ? 'bg-amber-500' : 'bg-blue-400'"
        ></span>
      </button>
      </template>
    </div>
    <!-- Workflow phase TOC -->
    <div
      v-else-if="isWorkflow"
      ref="tocScrollEl"
      class="flex-1 min-h-0 overflow-y-auto pr-1 space-y-3 [scrollbar-gutter:stable] [scrollbar-width:thin] [overscroll-behavior:contain]"
    >
      <!-- Declared phase plan (live runs only): manifest phaseIndex isn't
           written until completion, so surface the script's planned phases. -->
      <div
        v-if="!hasPhaseSpans && phasePlan.length"
        class="rounded-md border border-dashed border-slate-200 bg-slate-50/60 px-2 py-1.5"
      >
        <div class="text-[10px] uppercase tracking-wider text-slate-400 font-semibold mb-1">{{ t('sessions.conversation_toc.planned_phases') }}</div>
        <div class="space-y-1">
          <div v-for="(ph, i) in phasePlan" :key="i" class="flex items-start gap-1.5">
            <span class="mt-px inline-flex items-center justify-center shrink-0 w-4 h-4 rounded bg-slate-200 text-slate-500 text-[10px] font-bold tabular-nums">{{ i + 1 }}</span>
            <div class="min-w-0 flex-1">
              <div class="text-[11px] font-medium text-slate-500 leading-tight truncate" :title="ph.detail || ph.title">{{ ph.title }}</div>
            </div>
          </div>
        </div>
        <div class="text-[10px] text-slate-400 italic mt-1">{{ t('sessions.conversation_toc.grouped_on_completion') }}</div>
      </div>
      <div v-for="p in phaseItems" :key="p.phaseSpanId">
        <!-- Running band header (live: agents not yet phase-mapped) -->
        <div v-if="p.running" class="px-1.5 py-1">
          <div class="flex items-center gap-1.5 text-[10px] uppercase tracking-wider text-slate-400 font-semibold">
            <span class="inline-block w-1.5 h-1.5 rounded-full bg-blue-400 animate-pulse shrink-0"></span>
            <span>{{ t('sessions.conversation_toc.running') }}</span>
            <span class="ml-auto normal-case tracking-normal tabular-nums" :title="t('sessions.conversation_toc.agents_title')">{{ t('sessions.conversation_toc.agents_done', { done: p.doneCount, total: p.agentCount }) }}</span>
          </div>
        </div>
        <!-- Phase header (completed runs: real phases) -->
        <div
          v-else
          class="cursor-pointer rounded-md px-1.5 py-1 transition-colors hover:bg-emerald-50/70"
          :class="selectedSpan && selectedSpan.span_id === p.phaseSpanId ? 'bg-emerald-50 ring-1 ring-emerald-200' : ''"
          @click="$emit('select-workflow-row', p.phaseSpanId)"
        >
          <div class="flex items-start gap-1.5">
            <span
              class="mt-px inline-flex items-center justify-center shrink-0 w-4 h-4 rounded text-[10px] font-bold tabular-nums"
              :class="p.complete ? 'bg-emerald-100 text-emerald-700'
                : p.agentCount ? 'bg-blue-100 text-blue-700' : 'bg-slate-100 text-slate-400'"
            ><Icon v-if="p.complete" name="check" :size="11" /><template v-else>{{ p.index }}</template></span>
            <div class="min-w-0 flex-1">
              <div class="text-xs font-semibold text-slate-800 leading-tight flex items-center gap-1.5">
                <span class="truncate" :title="p.title">{{ p.title }}</span>
                <span
                  v-if="p.inProgress"
                  class="inline-block w-1.5 h-1.5 rounded-full bg-blue-400 animate-pulse shrink-0"
                  :title="t('sessions.conversation_toc.phase_in_progress')"
                ></span>
              </div>
              <div v-if="p.detail" class="text-[10px] text-slate-400 leading-snug truncate" :title="p.detail">{{ p.detail }}</div>
              <div class="mt-0.5 flex items-center gap-1 text-[10px] text-slate-400 leading-tight">
                <span v-if="p.agentCount" class="font-medium tabular-nums" :title="t('sessions.conversation_toc.agents_title')">{{ t('sessions.conversation_toc.agents_done', { done: p.doneCount, total: p.agentCount }) }}</span>
                <span v-else class="font-medium text-slate-300">{{ t('sessions.conversation_toc.pending') }}</span>
                <template v-if="p.tokens">
                  <span class="text-slate-300">·</span>
                  <span class="tabular-nums" :title="t('sessions.conversation_toc.phase_tokens_title')">{{ fmtTokens(p.tokens) }}</span>
                </template>
              </div>
            </div>
          </div>
        </div>
        <!-- Agents under this phase (connector rail on the left). -->
        <div v-if="p.agents.length" class="mt-1 ml-2.5 pl-2.5 border-l border-slate-200 space-y-0.5">
          <div
            v-for="a in p.agents"
            :key="a.spanId"
            class="cursor-pointer rounded px-1.5 py-1 transition-colors hover:bg-slate-50"
            :class="selectedSpan && selectedSpan.span_id === a.spanId ? 'bg-blue-50 ring-1 ring-blue-200' : ''"
            @click="$emit('select-workflow-row', a.spanId)"
          >
            <div
              class="flex items-center gap-1.5 text-[11px] leading-tight"
              :class="a.done ? 'text-slate-600' : a.running ? 'text-blue-700 font-semibold' : 'text-slate-400'"
            >
              <span
                v-if="a.done"
                class="shrink-0 w-2 inline-flex justify-center text-emerald-500"
                :title="t('sessions.conversation_toc.done')"
              ><Icon name="check" :size="11" /></span>
              <span
                v-else-if="a.running"
                class="inline-block w-2 h-2 rounded-full shrink-0 bg-blue-500 ring-2 ring-blue-200 animate-pulse"
                :title="t('sessions.conversation_toc.running_title')"
              ></span>
              <span
                v-else
                class="inline-block w-2 h-2 rounded-full border border-slate-300 shrink-0"
                :title="a.state || t('sessions.conversation_toc.queued')"
              ></span>
              <span class="truncate">{{ a.label }}</span>
            </div>
            <div
              v-if="a.model || a.tokens || a.toolCalls"
              class="ml-3 mt-0.5 flex flex-wrap items-center gap-x-1 gap-y-0.5 text-[10px] text-slate-400 leading-tight"
            >
              <span
                v-if="a.model"
                class="inline-flex items-center rounded bg-slate-100 text-slate-500 px-1 font-medium"
                :title="a.model"
              >{{ fmtModel(a.model) }}</span>
              <span v-if="a.tokens" class="tabular-nums" :title="t('sessions.conversation_toc.output_tokens')">{{ fmtTokens(a.tokens) }}</span>
              <template v-if="a.toolCalls">
                <span class="text-slate-300">·</span>
                <span class="tabular-nums">{{ t('sessions.conversation_toc.tools', { n: a.toolCalls }, a.toolCalls) }}</span>
              </template>
            </div>
          </div>
        </div>
      </div>
    </div>
    <div v-else-if="!turnItems.length" class="text-xs text-slate-400">
      {{ t('sessions.conversation_toc.no_prompts') }}
    </div>
    <div
      v-else
      ref="tocScrollEl"
      class="flex-1 min-h-0 overflow-y-auto pr-1 space-y-[3px] [scrollbar-gutter:stable] [scrollbar-width:thin] [overscroll-behavior:contain]"
    >
      <div
        v-for="item in turnItems"
        :key="item.promptSpanId"
        :ref="(el) => { if (el) turnTocRefs.set(item.promptSpanId, el) }"
        tabindex="0"
        class="cursor-pointer rounded-[9px] px-2.5 py-[9px] transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-blue-500"
        :class="activeTurnIdx === item.idx ? 'bg-slate-50' : ''"
        @click="$emit('select-turn', item)"
        @mouseenter="hoveredId = item.promptSpanId"
        @mouseleave="hoveredId = ''"
      >
        <div class="mb-[5px] flex items-center gap-[7px]">
          <span
            class="inline-flex h-[18px] w-[18px] shrink-0 items-center justify-center rounded-md text-[10px] font-bold tabular-nums"
            :class="activeTurnIdx === item.idx ? 'bg-purple-600 text-white' : 'bg-purple-100 text-purple-700'"
          >{{ item.idx + 1 }}</span>
          <span class="font-mono text-[11px] text-slate-400">{{ fmtTime(item.timestamp) }}</span>
        </div>
        <!-- Two lines, not one: a 32-char truncation cut nearly every prompt
             mid-first-clause, which is not enough to tell two turns apart. -->
        <div
          class="line-clamp-2 text-[12px] leading-[1.35]"
          :class="activeTurnIdx === item.idx ? 'text-slate-700' : 'text-slate-500'"
          :title="item.promptText"
        >{{ truncate(item.promptText, 140) }}</div>
        <div class="text-[10.5px] text-slate-400 font-mono mt-[7px] flex flex-wrap items-center gap-x-[7px] gap-y-0.5 tabular-nums">
          <span v-if="item.turnAgg?.costUsd != null" class="font-bold text-emerald-600">{{ fmtCost(item.turnAgg.costUsd) }}</span>
          <span v-if="item.turnAgg?.inputTokens">{{ fmtTokens(item.turnAgg.inputTokens) }}/{{ fmtTokens(item.turnAgg.outputTokens || 0) }}</span>
          <span v-if="item.durationMs">{{ fmtDuration(item.durationMs) }}</span>
        </div>
        <!-- Consumption bar, scaled against the heaviest turn in this session:
             the absolute token counts above don't show which turn dominated
             the bill, and that is the thing a reader scans the rail for. -->
        <div
          v-if="turnConsumptionPct(item)"
          class="mt-[5px] h-1 overflow-hidden rounded-full bg-slate-100"
        >
          <div
            class="h-full rounded-full"
            :class="turnConsumptionPct(item) > 66 ? 'bg-amber-500' : 'bg-blue-400'"
            :style="{ width: turnConsumptionPct(item) + '%' }"
          ></div>
        </div>
        <div
          v-if="hoveredId === item.promptSpanId"
          class="mt-[7px] flex items-center gap-1 border-t border-dashed border-slate-200 pt-[7px] text-[10px]"
          data-testid="toc-turn-reveal"
        >
          <ConversationTurnMeta :metrics="turnMetrics(item)" chip-class="rounded-[5px] px-1.5" />
          <span class="ml-auto shrink-0 text-slate-400">{{ expandedPromptIds.has(item.promptSpanId) ? t('sessions.conversation_toc.click_to_jump') : t('sessions.conversation_toc.click_to_open') }}</span>
        </div>
      </div>
    </div>
    <Button
      variant="link"
      size="sm"
      class="shrink-0 mt-2 pt-2 border-t border-slate-100 text-[11px]"
      :class="railMini ? 'justify-center' : ''"
      :title="t('sessions.conversation_toc.jump_live_title')"
      :aria-label="t('sessions.conversation_toc.jump_live')"
      @click="jumpToLive"
    ><Icon name="chevron-down" :size="12" /><template v-if="!railMini">{{ t('sessions.conversation_toc.jump_live') }}</template></Button>
    <ConversationTurnFlyout
      v-if="flyoutItem && flyoutAnchor"
      :item="flyoutItem"
      :metrics="turnMetrics(flyoutItem)"
      :expanded="expandedPromptIds.has(flyoutItem.promptSpanId)"
      :anchor="flyoutAnchor"
    />
  </aside>
</template>

<style scoped>
.toc-rail { transition: width 240ms cubic-bezier(0.4, 0, 0.2, 1); }

/* Bounded layout: the rail is a full-height column beside the feed and already
   scrolls inside itself, so the sticky offset and the fitted max-height it
   needs while the PAGE scrolls would only strand it short of the bottom.
   `!important` beats the inline max-height those two share. */
.trace-bounded .toc-rail {
  position: static;
  align-self: stretch;
  min-height: 0;
  max-height: none !important;
}

@media (prefers-reduced-motion: reduce) {
  .toc-rail { transition: none; }
}
</style>

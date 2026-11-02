<script setup>
// Session vitals: the six numbers that answer "how big was this session?" —
// spans, duration, context peak, tokens, cost, turns.
//
// These used to live as ~12 text fragments inside the header's wrapping meta
// paragraph, where a long trace id or model name reflowed them unpredictably.
// Pulling them into a fixed cell grid gives each one a stable slot and a
// scannable label, and lets the context cell carry a gauge instead of a
// color-coded pill.
//
// Purely presentational: every input arrives as a prop, and a cell whose
// source value is missing renders an em-dash rather than disappearing (a
// vanishing cell would reflow the grid on every live poll).
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { fmtTokens, fmtCost } from '../utils/traceFormatters.js'
import { DURATION, fmtDuration } from '../utils/time.js'

const props = defineProps({
  session: { type: Object, required: true },
  traceDuration: { type: Number, default: 0 },
  activeWorkMs: { type: Number, default: 0 },
  // /tool-rollup payload — supplies true spend + the tool-call count. Null
  // until the fetch lands.
  rollupData: { type: Object, default: null },
  turnCount: { type: [Number, null], default: null },
  agentCount: { type: Number, default: 0 },
})
const { t } = useI18n()

const EMPTY = '—'

const toolCalls = computed(() => {
  const rows = props.rollupData?.rollup
  if (!Array.isArray(rows)) return null
  return rows
    .filter(r => !['assistant_text', 'assistant_thinking'].includes(r.name))
    .reduce((n, r) => n + (r.calls || 0), 0)
})

// True spend = main-model bill + server-side sub-model (advisor) spend.
// `session_cost_usd` alone under-reports, so prefer total_spend_usd.
const spend = computed(() => {
  const d = props.rollupData
  if (!d) return null
  const usd = d.total_spend_usd ?? d.session_cost_usd
  return Number.isFinite(usd) ? usd : null
})

const totalTokens = computed(() => {
  const d = props.rollupData
  const t = d?.total_spend_tokens ?? d?.session_total_tokens
  return Number.isFinite(t) && t > 0 ? t : (props.session?.total_tokens ?? null)
})

const activePct = computed(() => {
  if (!props.traceDuration || !props.activeWorkMs) return null
  return Math.round((props.activeWorkMs / props.traceDuration) * 100)
})

// Live context peak (since the last /compact) — the same number the terminal
// shows, and the same one the header's ctx chip used to carry.
const ctxTokens = computed(() => props.session?.live_context_tokens
  ?? props.session?.peak_main_context_tokens
  ?? props.session?.peak_context_tokens
  ?? null)

const ctxPct = computed(() => {
  const p = props.session?.context_pct
  return Number.isFinite(p) ? p : null
})

// Gauge color tracks the same thresholds the old ctx pill used, so a session
// that read "amber" before still reads amber.
const ctxTone = computed(() => {
  const p = ctxPct.value
  if (p == null) return { text: 'text-slate-400', bar: 'bg-slate-300' }
  if (p >= 80) return { text: 'text-red-600', bar: 'bg-red-500' }
  if (p >= 50) return { text: 'text-amber-600', bar: 'bg-amber-500' }
  return { text: 'text-emerald-600', bar: 'bg-emerald-500' }
})

const spanCount = computed(() =>
  props.session?.span_count_total ?? props.session?.spans?.length ?? null)

// A missing metric renders as EMPTY in the value slot and as nothing at all in
// the sub-line. Hoisted so each cell below stays a flat literal.
const shown = (value, format) => (value != null ? format(value) : EMPTY)
const subOf = (value, format) => (value != null ? format(value) : '')

const ctxSub = computed(() => {
  const window = props.session?.context_window_tokens
  if (ctxTokens.value == null || !window) return ''
  return `${fmtTokens(ctxTokens.value)} / ${fmtTokens(window)}`
})

// The spans cell's sub-line. `span_count_delegated` is the share of
// span_count_total served by a subagent's own trace rather than shown here —
// named so the two numbers don't read as an unexplained gap. Absent when
// nothing was delegated.
const spansSub = computed(() => {
  const parts = []
  if (toolCalls.value != null) parts.push(t('sessions.trace_vitals_strip.tool_calls', { n: toolCalls.value }))
  const delegated = props.session?.span_count_delegated
  if (delegated) parts.push(t('sessions.trace_vitals_strip.in_subagents', { n: delegated }))
  return parts.join(' · ')
})

const ctxGauge = computed(() => (ctxPct.value == null
  ? null
  : { pct: Math.min(100, ctxPct.value), bar: ctxTone.value.bar }))

const cells = computed(() => [
  {
    key: 'spans',
    label: t('sessions.trace_vitals_strip.spans.label'),
    value: shown(spanCount.value, String),
    sub: spansSub.value,
    tone: 'text-slate-900',
    title: t('sessions.trace_vitals_strip.spans.title'),
  },
  {
    key: 'duration',
    label: t('sessions.trace_vitals_strip.duration.label'),
    value: fmtDuration(Math.round(props.traceDuration), { ...DURATION.units, empty: EMPTY }),
    sub: subOf(activePct.value, p => t('sessions.trace_vitals_strip.active', { pct: p })),
    tone: 'text-slate-900',
    title: t('sessions.trace_vitals_strip.duration.title'),
  },
  {
    key: 'context',
    label: t('sessions.trace_vitals_strip.context.label'),
    value: shown(ctxPct.value, p => `${p}%`),
    sub: ctxSub.value,
    tone: ctxTone.value.text,
    gauge: ctxGauge.value,
    title: t('sessions.trace_vitals_strip.context.title'),
  },
  {
    key: 'tokens',
    label: t('sessions.trace_vitals_strip.tokens.label'),
    value: shown(totalTokens.value, fmtTokens),
    sub: t('sessions.trace_vitals_strip.tokens_sub'),
    tone: 'text-slate-900',
    title: t('sessions.trace_vitals_strip.tokens.title'),
  },
  {
    key: 'cost',
    label: t('sessions.trace_vitals_strip.cost.label'),
    value: shown(spend.value, fmtCost),
    sub: props.rollupData?.subagent_cost_usd ? t('sessions.trace_vitals_strip.incl_sub_model') : t('sessions.trace_vitals_strip.main_model'),
    tone: 'text-emerald-600',
    title: t('sessions.trace_vitals_strip.cost.title'),
  },
  {
    key: 'turns',
    label: t('sessions.trace_vitals_strip.turns.label'),
    value: shown(props.turnCount, String),
    sub: props.agentCount ? t('sessions.trace_vitals_strip.agents', { n: props.agentCount }, props.agentCount) : '',
    tone: 'text-slate-900',
    title: t('sessions.trace_vitals_strip.turns.title'),
  },
])
</script>

<template>
  <!-- Grid, not a flex row: six equal cells at 390px would each be ~60px and
       force the page into a horizontal scroll. It reflows to 2/3/6 columns
       instead, so the strip never widens `.content-scroll`. -->
  <dl
    class="mb-4 grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-slate-200 bg-slate-200 sm:grid-cols-3 lg:grid-cols-6"
    data-testid="trace-vitals-strip"
  >
    <div
      v-for="c in cells"
      :key="c.key"
      class="flex min-w-0 flex-col gap-1.5 bg-slate-50 px-3.5 py-2.5"
      :title="c.title"
    >
      <dt class="text-[10px] font-semibold uppercase tracking-[0.08em] text-slate-400">{{ c.label }}</dt>
      <dd class="m-0 text-[19px] font-bold leading-none tabular-nums" :class="c.tone">{{ c.value }}</dd>
      <div v-if="c.gauge" class="h-[5px] overflow-hidden rounded-full bg-slate-200">
        <div class="h-full rounded-full" :class="c.gauge.bar" :style="{ width: c.gauge.pct + '%' }"></div>
      </div>
      <div
        v-if="c.sub"
        class="truncate font-mono text-[10.5px] leading-none text-slate-400"
      >{{ c.sub }}</div>
    </div>
  </dl>
</template>

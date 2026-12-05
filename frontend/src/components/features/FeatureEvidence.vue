<script setup>
// The session list — the *evidence* for an upper bound, not decoration.
// "$41.90 across 9 sessions" is unfalsifiable without the nine rows.
//
// Row identity is the CLI's: date · trace_id[:8] · title. The 8-char prefix is
// ported verbatim, because it is what lets an id carry by eye between
// `regin stats sessions`, the CLI ledger and this page. The 44-char title
// truncation is not — that was a fixed-width-terminal concession, and CSS
// truncates at the column's real width instead.
//
// When gaps outnumber the rows they qualify, each becomes a **ghost row**:
// hatched, sized like the sessions it is missing, occupying list real estate
// rather than shrinking to `· 5` in grey. A gap must never be smaller than the
// thing it qualifies. Below that threshold it stays a footer line, because
// four ghost rows above two real ones would make the page look like it is
// mostly absence.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import SessionAgentIcon from '../sessions/SessionAgentIcon.vue'
import { gapList, gapTotal, money } from '../../utils/ledgerFormat'
import { SESSIONS_ANCHOR } from '../../utils/featureLinks'

const props = defineProps({
  rows: { type: Array, default: () => [] },
  gaps: { type: Object, default: () => ({}) },
  // The trace route is admin-only. A non-admin still sees every row —
  // omitting one would make a withheld session indistinguishable from a gap,
  // and the cost above is a sum over exactly these rows.
  canOpenTrace: { type: Boolean, default: true },
  canUndeclare: { type: Boolean, default: true },
})
defineEmits(['undeclare'])
const { t } = useI18n()

const gaps = computed(() => gapList(props.gaps))
const ghosts = computed(() => gapTotal(props.gaps) > props.rows.length)

// `declared` is the default and wears no tag; a `run` whose task is linked
// beside it would only repeat the link.
function provenanceTag(r) {
  if (!r.is_primary || r.provenance === 'declared') return ''
  if (r.provenance === 'run' && r.task_id) return ''
  return r.provenance
}
</script>

<template>
  <!-- The address the sessions figure links to. A count is a claim about rows,
       and a claim with no way through to the rows is the one-way street this
       id closes; the sessions LIST cannot be scoped to a feature by URL, so
       this page is where "9 sessions" resolves. -->
  <div :id="SESSIONS_ANCHOR" class="ev">
    <div v-if="!rows.length" class="ev-empty" data-testid="none-declared">
      <strong>{{ t('misc.feature_evidence.none_declared') }}</strong>
      <i18n-t keypath="misc.feature_evidence.none_declared_body" tag="p" scope="global">
        <template #zero><span class="ev-zero">$0.00</span></template>
      </i18n-t>
    </div>

    <ul v-else class="ledger-list ledger-grid ev-list">
      <li v-for="r in rows" :key="r.trace_id" class="ledger-row ev-row" data-pl-part="ledger-row">
        <SessionAgentIcon :s="r" size="sm" />
        <span class="ev-date">{{ r.date }}</span>
        <component
          :is="canOpenTrace ? 'router-link' : 'span'"
          :to="canOpenTrace ? `/trace/sessions/${r.trace_id}` : undefined"
          class="ev-id"
          :class="canOpenTrace ? 'ev-id-link' : ''"
          :title="r.trace_id"
        >{{ r.short_trace }}</component>
        <!-- A skill-line title names how the session was driven, not what it
             built; the server swaps in the task's title and the command
             becomes a chip, so N runs of one skill stop reading identically. -->
        <span class="ev-title" :title="r.title">{{ r.display_title || r.title || '—' }}</span>
        <span v-if="r.command && r.display_title !== r.title" class="ev-cmd">{{ r.command }}</span>

        <span v-if="!r.is_primary" class="ledger-tag ledger-tag-amber">{{ t('misc.feature_evidence.shared') }}</span>
        <!-- The tag is the reason this session is counted, so a `run` one
             that names no task is a provenance nobody can audit. A declared
             session a run also produced links its task the same way. -->
        <router-link
          v-else-if="r.task_id"
          class="ledger-tag"
          :to="`/tasks/${r.task_id}`"
        >{{ t('misc.feature_evidence.task', { id: r.task_id }) }}</router-link>
        <span v-if="provenanceTag(r)" class="ledger-tag">{{ provenanceTag(r) }}</span>
        <span v-if="r.round" class="ledger-tag">{{ t('misc.feature_evidence.round', { n: r.round }) }}</span>

        <span
          class="ev-cost"
          :class="r.cost_usd === null ? 'is-gap' : (r.cost_usd === 0 ? 'is-elsewhere' : '')"
        >
          <template v-if="r.cost_usd === null">{{ t('misc.feature_evidence.no_usage') }}</template>
          <template v-else-if="r.cost_usd === 0">{{ t('misc.feature_evidence.charged_elsewhere') }}</template>
          <template v-else>{{ money(r.cost_usd) }}</template>
        </span>

        <!-- Absent, never disabled, on a task-lane row: there is no row to
             delete, and a greyed button would claim the act is
             possible-but-not-now. The tag beside it points at the task where
             the assertion can actually be withdrawn. -->
        <Button
          v-if="canUndeclare && r.provenance !== 'run'"
          class="ev-undeclare ledger-reveal"
          variant="ghost" size="sm"
          :aria-label="t('misc.feature_evidence.undeclare_aria', { id: r.short_trace })"
          :title="t('misc.feature_evidence.undeclare', { id: r.short_trace })"
          @click="$emit('undeclare', r)"
        ><Icon name="trash" :size="12" /></Button>
      </li>

      <template v-if="ghosts">
        <li v-for="g in gaps" :key="g.name" class="ledger-row ledger-row-static ev-ghost">
          <span class="ev-date">—</span>
          <span class="ev-id">×{{ g.count }}</span>
          <span class="ev-title">{{ g.label }} — {{ g.blurb }}</span>
          <span class="ev-cost is-gap">{{ t('misc.feature_evidence.not_counted') }}</span>
        </li>
      </template>
    </ul>

    <p v-if="!ghosts && gaps.length" class="ev-gaps">
      <Icon name="alert-triangle" :size="12" />
      <span v-for="g in gaps" :key="g.name" :title="g.blurb">
        <b>{{ g.count }}</b> {{ g.label }}
      </span>
    </p>
  </div>
</template>

<style scoped>
.ev-list { margin-top: 0; }
.ev-row, .ev-ghost {
    display: flex; align-items: center; gap: 0.65rem;
    min-height: calc(1.5rem + 0.9rem + 1px); white-space: nowrap;
}
.ev-row > * { flex-shrink: 0; }
.ev-ghost {
    color: var(--color-fg-faint);
    background: repeating-linear-gradient(
        135deg, transparent 0 6px, var(--color-slate-50) 6px 12px);
}
.ev-date {
    width: 5.5rem; flex: none; font-family: var(--font-mono, monospace);
    font-size: 11px; color: var(--color-fg-faint);
    font-variant-numeric: tabular-nums;
}
.ev-id {
    width: 4.75rem; flex: none; font-family: var(--font-mono, monospace);
    font-size: 11.5px; color: var(--color-fg-subtle);
}
.ev-id-link { color: var(--color-primary); text-decoration: none; }
.ev-id-link:hover { text-decoration: underline; }
.ev-row > .ev-title, .ev-title {
    flex: 1 1 auto; min-width: 0; overflow: hidden;
    text-overflow: ellipsis; white-space: nowrap; color: var(--color-fg);
}
.ev-cmd {
    flex: 0 1 auto; min-width: 0; overflow: hidden; text-overflow: ellipsis;
    font-family: var(--font-mono, monospace); font-size: 10.5px;
    color: var(--color-fg-faint);
}
.ev-ghost .ev-title { font-style: italic; }
.ev-cost {
    width: 8.5rem; flex: none; text-align: right;
    font-family: var(--font-mono, monospace); font-size: 12px;
    font-variant-numeric: tabular-nums; color: var(--color-fg);
}
.ev-cost.is-gap { color: var(--color-amber-700); font-style: italic; }
.ev-cost.is-elsewhere { color: var(--color-fg-faint); font-style: italic; }
.ev-undeclare { flex: none; }
.ev-undeclare:hover {
    background: var(--color-danger-soft); color: var(--color-danger);
}
.ev-empty {
    border: 1px dashed var(--color-border-strong); border-radius: 0.6rem;
    padding: 0.9rem 1rem; color: var(--color-fg-muted);
}
.ev-empty strong {
    display: block; font-family: var(--font-mono, monospace);
    font-size: 13px; color: var(--color-fg-subtle);
}
.ev-empty p { margin-top: 0.3rem; font-size: 12px; max-width: 46ch; }
.ev-zero { text-decoration: line-through; color: var(--color-fg-faint); }
.ev-gaps {
    display: flex; align-items: center; gap: 0.75rem; flex-wrap: wrap;
    margin-top: 0.5rem; font-size: 11.5px; color: var(--color-amber-800);
}
.ev-gaps b { font-variant-numeric: tabular-nums; }
@container (max-width: 719.98px) {
    .ev-date { display: none; }
    .ev-cost { width: auto; }
}
/* A phone: title and cost share the first line, and the row's identity —
   date · trace · tags — wraps beneath it. The zero-height ::before is the
   line break; flex has no other way to force one between siblings. */
@container (max-width: 479.98px) {
    .ev-row, .ev-ghost { flex-wrap: wrap; row-gap: 0.1rem; }
    .ev-row::before, .ev-ghost::before { content: ''; order: -1; flex-basis: 100%; height: 0; }
    .ev-row > .ev-title, .ev-title { order: -3; flex: 1 1 0; }
    .ev-cost { order: -2; }
    .ev-date { display: inline; width: auto; }
    .ev-id { width: auto; }
    .ev-undeclare { margin-left: auto; }
}
</style>

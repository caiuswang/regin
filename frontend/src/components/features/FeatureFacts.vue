<script setup>
// The overview's right rail: what is owed next, and three facts — how far
// the work is, what it has cost, and what is wrong with it.
//
// Each fact is a sentence rather than a tile, and each count in it is read
// off the same field its workbench section draws (R8): the task list's own
// statuses, the ledger's `cost` / `work_time` / `sessions`, and
// `defects`. Every fact links through to the rows
// it counts. The task list is the overview's, passed in, so the page asks
// for it once.
//
// Ship is offered here only in the plain case — building, nothing open
// against it. Anything else is a judgement the workbench's Ship and its
// confirm exist to make.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import FeatureNextStep from './FeatureNextStep.vue'
import { DEFECTS_ANCHOR, SESSIONS_ANCHOR, TASKS_ANCHOR } from '../../utils/featureLinks'
import { money } from '../../utils/ledgerFormat'
import { fmtDuration } from '../../utils/time.js'
import { useLedger } from './ledgerContext.js'

const props = defineProps({
  tasks: { type: Array, default: null },
  collapsible: { type: Boolean, default: false },
})
defineEmits(['collapse'])

const { ledger, offers, busyAction, writeFailed, ship } = useLedger()
const { t } = useI18n()
const l = computed(() => ledger.value)

const taskTally = computed(() => {
  const items = props.tasks || []
  return {
    total: items.length,
    done: items.filter(task => task.status === 'done').length,
    running: items.filter(task => task.status === 'running').length,
  }
})

const workbench = (anchor) => ({ name: 'feature-workbench', params: { id: l.value.id }, hash: `#${anchor}` })

// Blocking is the ship check's word, as on the workbench's Ship.
const canShipDirect = computed(() =>
  l.value.stage.stage === 'building' && !l.value.ship_check?.open_defects?.length && offers('ship'))

const sessionLine = computed(() => t('pipeline.feature_ledger_view.facts.sessions',
  { n: l.value.sessions.rows.length }, l.value.sessions.rows.length))
</script>

<template>
  <aside class="ff" data-testid="feature-facts" data-pl-part="facts">
    <section class="ff-next" data-pl-part="facts-next">
      <div class="ff-head">
        <h2 class="ff-eyebrow" data-pl-part="eyebrow">{{ t('pipeline.feature_ledger_view.facts.next') }}</h2>
        <Button
          v-if="collapsible"
          variant="ghost" size="icon" class="ff-collapse"
          data-testid="overview-rail-collapse"
          :aria-label="t('pipeline.feature_ledger_view.overview.rail_hide')"
          :title="t('pipeline.feature_ledger_view.overview.rail_hide')"
          @click="$emit('collapse')"
        >
          <Icon name="panel-right-close" :size="15" />
        </Button>
      </div>
      <p class="ff-blurb" data-pl-part="facts-blurb">{{ l.stage.blurb }}</p>
      <FeatureNextStep :step="l.next_step" data-pl-part="next-step" />
      <Button
        v-if="canShipDirect"
        variant="secondary" size="sm" class="ff-ship"
        data-testid="overview-ship"
        :disabled="Boolean(busyAction)"
        :aria-label="t('misc.feature_stage_line.ship_aria', { title: l.title })"
        @click="ship"
      >
        <Icon name="check" :size="12" />
        {{ busyAction === 'ship' ? t('misc.feature_stage_line.shipping') : t('pipeline.feature_ledger_view.facts.ship_direct') }}
      </Button>
      <p v-if="writeFailed" class="ff-fail" role="alert" data-testid="feature-write-failed">{{ writeFailed }}</p>
    </section>

    <div class="ff-facts" data-pl-part="facts-list">
    <router-link :to="workbench(TASKS_ANCHOR)" class="ff-fact" data-testid="fact-tasks" data-pl-part="fact">
      <template v-if="!props.tasks">{{ t('common.status.loading') }}</template>
      <template v-else-if="!taskTally.total">{{ t('pipeline.feature_ledger_view.facts.tasks_none') }}</template>
      <template v-else>
        <i18n-t keypath="pipeline.feature_ledger_view.facts.tasks" scope="global">
          <template #done><b class="ff-big" data-pl-part="fact-big">{{ taskTally.done }}</b></template>
          <template #total><b class="ff-big" data-pl-part="fact-big">{{ taskTally.total }}</b></template>
        </i18n-t><template v-if="taskTally.running">{{ t('pipeline.feature_ledger_view.facts.running', { n: taskTally.running }) }}</template>
      </template>
    </router-link>

    <router-link :to="workbench(SESSIONS_ANCHOR)" class="ff-fact" data-testid="fact-cost" data-pl-part="fact">
      <template v-if="l.cost.usd === null">{{ t('pipeline.feature_ledger_view.facts.cost_none') }}</template>
      <i18n-t v-else keypath="pipeline.feature_ledger_view.facts.cost" scope="global">
        <template #usd><b class="ff-big" data-pl-part="fact-big">{{ money(l.cost.usd) }}</b></template>
        <template #time><b class="ff-big" data-pl-part="fact-big">{{ fmtDuration(l.work_time.active_work_ms, 'clock') }}</b></template>
      </i18n-t>
      {{ ' ' + sessionLine }}
    </router-link>

    <router-link
      :to="workbench(DEFECTS_ANCHOR)"
      :class="['ff-fact', { 'is-alarm': l.defects.open }]"
      data-testid="fact-defects"
      data-pl-part="fact"
      :data-tone="l.defects.open ? 'alarm' : undefined"
    >
      <i18n-t v-if="l.defects.open" keypath="pipeline.feature_ledger_view.facts.defects_open" :plural="l.defects.open" tag="span" scope="global">
        <template #n><b class="ff-big" data-pl-part="fact-big">{{ l.defects.open }}</b></template>
      </i18n-t>
      <template v-else>{{ t('pipeline.feature_ledger_view.facts.defects_none') }}</template>
      <template v-if="l.defects.escapes">{{ ' ' }}<i18n-t keypath="pipeline.feature_ledger_view.facts.defects_escaped" :plural="l.defects.escapes" tag="span" scope="global">
          <template #n><b class="ff-big" data-pl-part="fact-big">{{ l.defects.escapes }}</b></template>
        </i18n-t></template>
    </router-link>
    </div>

    <router-link
      :to="{ name: 'feature-workbench', params: { id: l.id } }"
      class="ff-more" data-testid="facts-workbench-link" data-pl-part="facts-more"
    >{{ t('pipeline.feature_ledger_view.facts.to_workbench') }}</router-link>
  </aside>
</template>

<style scoped>
.ff { display: flex; flex-direction: column; gap: 1.75rem; min-width: 0; }
.ff-next {
    display: flex; flex-direction: column; align-items: flex-start; gap: 0.375rem;
    padding-top: 0.875rem; border-top: 1px solid var(--skin-ink, var(--color-border-strong));
}
.ff-head { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; align-self: stretch; }
.ff-collapse { width: 1.75rem; height: 1.75rem; margin: -0.375rem -0.25rem -0.375rem 0; }
@media (max-width: 1023px) {
    .ff-collapse { display: none; }
}
.ff-eyebrow {
    font-family: var(--font-mono); font-size: 11px; font-weight: 500;
    letter-spacing: 0.1em; text-transform: uppercase; color: var(--color-fg-subtle);
}
.ff-blurb { font-size: 15px; line-height: 1.5; color: var(--color-slate-700); text-wrap: pretty; }
/* The rail's column is the link's limit: in a flex-start column it would
   size to its whole sentence and push the page sideways on a phone. */
.ff-next :deep(.fns) {
    max-width: 100%; white-space: normal;
    font-size: 13px; font-weight: 600; color: var(--color-fg);
    border-bottom: 1px solid var(--color-border-strong);
}
.ff-next :deep(.fns:hover) { color: var(--color-blue-700); border-color: currentColor; text-decoration: none; }
.ff-ship { margin-top: 0.25rem; }
.ff-fail {
    border-radius: 0.25rem; background: var(--color-red-50); color: var(--color-red-700);
    padding: 0.35rem 0.55rem; font-size: 12px;
}
.ff-facts { display: flex; flex-direction: column; border-bottom: 1px solid var(--color-border); }
.ff-fact {
    display: block; padding: 0.875rem 0; border-top: 1px solid var(--color-border);
    font-size: 15px; line-height: 1.5;
    color: var(--color-slate-700); text-decoration: none; text-wrap: pretty;
}
.ff-fact:first-child { border-top-color: var(--skin-ink, var(--color-border-strong)); }
.ff-fact:hover { color: var(--color-blue-700); }
.ff-fact:focus-visible { outline: 2px solid var(--color-blue-500); outline-offset: 2px; }
.ff-fact.is-alarm { color: var(--color-red-700); }
.ff-fact.is-alarm > span + span::before { content: " "; }
/* Figures in the UI sans, not the display serif: Instrument Serif's
   condensed digits (a "1" that reads as "l") beside a Songti CJK run looked
   like two fonts fighting. Lining tabular figures keep counts and money even. */
.ff-big {
    font-size: 19px; font-weight: 600; letter-spacing: -0.01em;
    font-variant-numeric: lining-nums tabular-nums; color: var(--color-fg);
    white-space: nowrap;
}
.ff-fact.is-alarm .ff-big { color: inherit; }
.ff-more {
    font-size: 13px; font-weight: 600; color: var(--color-fg-muted); text-decoration: none;
}
.ff-more:hover { color: var(--color-fg); text-decoration: underline; }
</style>

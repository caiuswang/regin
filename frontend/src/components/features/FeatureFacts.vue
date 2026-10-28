<script setup>
// The overview's right rail: what is owed next, and three facts — how far
// the work is, what it has cost, and what is wrong with it.
//
// Each fact is a sentence rather than a tile, and each count in it is read
// off the same field its workbench section draws (R8): the task list's own
// statuses, the ledger's `cost` / `work_time` / `human_prompts`, and
// `defects`. Every fact links through to the rows it counts.
//
// Ship is offered here only in the plain case — building, nothing open
// against it. Anything else is a judgement the workbench's Ship and its
// confirm exist to make.
import { computed, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import FeatureNextStep from './FeatureNextStep.vue'
import { DEFECTS_ANCHOR, SESSIONS_ANCHOR, TASKS_ANCHOR } from '../../utils/featureLinks'
import { money } from '../../utils/ledgerFormat'
import { fmtDuration } from '../../utils/time.js'
import { useLedger } from './ledgerContext.js'

const { ledger, featureId, offers, busyAction, writeFailed, ship, onReload } = useLedger()
const { t } = useI18n()
const l = computed(() => ledger.value)

const tasks = ref(null)
async function loadTasks() {
  const want = featureId.value
  try {
    const body = await api.get(`/tasks?feature_id=${want}&sort=created:asc&size=200`)
    if (want === featureId.value) tasks.value = body.items || []
  } catch {
    if (want === featureId.value) tasks.value = null
  }
}
watch(featureId, loadTasks, { immediate: true })
onBeforeUnmount(onReload(loadTasks))

const taskTally = computed(() => {
  const items = tasks.value || []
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

const costLine = computed(() => {
  const x = l.value
  if (x.cost.usd === null) return t('pipeline.feature_ledger_view.facts.cost_none')
  return t('pipeline.feature_ledger_view.facts.cost', {
    usd: money(x.cost.usd),
    time: fmtDuration(x.work_time.active_work_ms, 'clock'),
  })
})
const sessionLine = computed(() => t('pipeline.feature_ledger_view.facts.sessions', {
  n: l.value.sessions.rows.length,
  prompts: l.value.human_prompts?.prompts ?? 0,
}, l.value.sessions.rows.length))
</script>

<template>
  <aside id="overview-status" class="ff" data-testid="feature-facts">
    <section class="ff-next">
      <h2 class="ff-eyebrow">{{ t('pipeline.feature_ledger_view.facts.next') }}</h2>
      <p class="ff-blurb">{{ l.stage.blurb }}</p>
      <FeatureNextStep :step="l.next_step" />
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

    <router-link :to="workbench(TASKS_ANCHOR)" class="ff-fact" data-testid="fact-tasks">
      <template v-if="!tasks">{{ t('common.status.loading') }}</template>
      <template v-else-if="!taskTally.total">{{ t('pipeline.feature_ledger_view.facts.tasks_none') }}</template>
      <template v-else>
        {{ t('pipeline.feature_ledger_view.facts.tasks', { done: taskTally.done, total: taskTally.total }) }}<template v-if="taskTally.running">{{ t('pipeline.feature_ledger_view.facts.running', { n: taskTally.running }) }}</template>
      </template>
    </router-link>

    <router-link :to="workbench(SESSIONS_ANCHOR)" class="ff-fact" data-testid="fact-cost">
      <span class="ff-strong">{{ costLine }}</span>
      <span class="ff-sub">{{ sessionLine }}</span>
    </router-link>

    <router-link
      :to="workbench(DEFECTS_ANCHOR)"
      :class="['ff-fact', { 'is-alarm': l.defects.open || l.defects.escapes }]"
      data-testid="fact-defects"
    >
      <template v-if="l.defects.open || l.defects.escapes">
        <span v-if="l.defects.open">{{ t('pipeline.feature_ledger_view.facts.defects_open', { n: l.defects.open }, l.defects.open) }}</span>
        <span v-if="l.defects.escapes">{{ t('pipeline.feature_ledger_view.facts.defects_escaped', { n: l.defects.escapes }, l.defects.escapes) }}</span>
      </template>
      <template v-else>{{ t('pipeline.feature_ledger_view.facts.defects_none') }}</template>
    </router-link>

    <router-link
      :to="{ name: 'feature-workbench', params: { id: l.id } }"
      class="ff-more" data-testid="facts-workbench-link"
    >{{ t('pipeline.feature_ledger_view.facts.to_workbench') }}</router-link>
  </aside>
</template>

<style scoped>
.ff { display: flex; flex-direction: column; min-width: 0; scroll-margin-top: 3.25rem; }
.ff-next {
    display: flex; flex-direction: column; align-items: flex-start; gap: 0.35rem;
    padding: 0.75rem 0; border-top: 1px solid var(--color-border-strong);
}
.ff-eyebrow {
    font-size: 10.5px; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
    color: var(--color-fg-subtle);
}
.ff-blurb { font-size: 0.8125rem; color: var(--color-fg); }
/* The rail's column is the link's limit: in a flex-start column it would
   size to its whole sentence and push the page sideways on a phone. */
.ff-next :deep(.fns) { max-width: 100%; white-space: normal; }
.ff-ship { margin-top: 0.25rem; }
.ff-fail {
    border-radius: 0.5rem; background: var(--color-red-50); color: var(--color-red-700);
    padding: 0.35rem 0.55rem; font-size: 12px;
}
.ff-fact {
    display: flex; flex-direction: column; gap: 0.15rem;
    padding: 0.75rem 0; border-top: 1px solid var(--color-border);
    font-size: 0.9375rem; color: var(--color-fg); text-decoration: none;
    font-variant-numeric: tabular-nums;
}
.ff-fact:hover { color: var(--color-primary); }
.ff-fact:focus-visible { outline: 2px solid var(--color-blue-500); outline-offset: 2px; }
.ff-fact.is-alarm { color: var(--color-danger); }
.ff-strong { font-weight: 600; }
.ff-sub { font-size: 0.8125rem; color: var(--color-fg-muted); }
.ff-more {
    padding: 0.75rem 0; border-top: 1px solid var(--color-border);
    font-size: 12px; font-weight: 600; color: var(--color-fg-muted); text-decoration: none;
}
.ff-more:hover { color: var(--color-fg); text-decoration: underline; }
</style>

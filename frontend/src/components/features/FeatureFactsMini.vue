<script setup>
// The facts rail folded to an icon column, as the app sidebar folds: the
// same three counts, figures only, each still linking to the rows it counts.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import { DEFECTS_ANCHOR, SESSIONS_ANCHOR, TASKS_ANCHOR } from '../../utils/featureLinks'
import { money } from '../../utils/ledgerFormat'
import { useLedger } from './ledgerContext.js'

const props = defineProps({
  tasks: { type: Array, default: null },
})
defineEmits(['expand'])

const { ledger } = useLedger()
const { t } = useI18n()
const l = computed(() => ledger.value)

const taskFigure = computed(() => {
  if (!props.tasks) return '…'
  return `${props.tasks.filter(task => task.status === 'done').length}/${props.tasks.length}`
})
const costFigure = computed(() => (l.value.cost.usd === null ? '—' : money(l.value.cost.usd)))
const workbench = (anchor) => ({ name: 'feature-workbench', params: { id: l.value.id }, hash: `#${anchor}` })
</script>

<template>
  <aside class="ffm" data-testid="feature-facts-mini" data-pl-part="facts-mini">
    <Button
      variant="ghost" size="icon" class="ffm-toggle"
      data-testid="overview-rail-expand"
      :aria-label="t('pipeline.feature_ledger_view.overview.rail_show')"
      :title="t('pipeline.feature_ledger_view.overview.rail_show')"
      @click="$emit('expand')"
    >
      <Icon name="panel-right-open" :size="15" />
    </Button>
    <router-link
      :to="workbench(TASKS_ANCHOR)" class="ffm-item" data-testid="fact-mini-tasks"
      :title="t('pipeline.feature_ledger_view.section.tasks')"
    >
      <Icon name="list-checks" :size="14" />
      <span class="ffm-fig">{{ taskFigure }}</span>
    </router-link>
    <router-link
      :to="workbench(SESSIONS_ANCHOR)" class="ffm-item" data-testid="fact-mini-cost"
      :title="t('pipeline.feature_ledger_view.section.sessions')"
    >
      <Icon name="clock" :size="14" />
      <span class="ffm-fig">{{ costFigure }}</span>
    </router-link>
    <router-link
      :to="workbench(DEFECTS_ANCHOR)"
      :class="['ffm-item', { 'is-alarm': l.defects.open }]" data-testid="fact-mini-defects"
      :title="t('pipeline.feature_ledger_view.section.defects')"
    >
      <Icon name="alert-triangle" :size="14" />
      <span class="ffm-fig">{{ l.defects.open }}</span>
    </router-link>
  </aside>
</template>

<style scoped>
.ffm {
    display: flex; flex-direction: column; align-items: center; gap: 0.25rem;
    padding: 0.375rem 0; border-left: 1px solid var(--color-border);
}
.ffm-toggle { margin-bottom: 0.5rem; }
.ffm-item {
    display: flex; flex-direction: column; align-items: center; gap: 0.2rem;
    width: 100%; padding: 0.5rem 0.125rem; border-radius: 0.375rem;
    color: var(--color-fg-muted); text-decoration: none;
}
.ffm-item:hover { color: var(--color-fg); background: var(--color-surface-2); }
.ffm-item.is-alarm { color: var(--color-red-700); }
.ffm-item:focus-visible { outline: 2px solid var(--color-blue-500); outline-offset: -2px; }
.ffm-fig {
    font-size: 11px; font-weight: 600; line-height: 1.2;
    font-variant-numeric: lining-nums tabular-nums; white-space: nowrap;
}
</style>

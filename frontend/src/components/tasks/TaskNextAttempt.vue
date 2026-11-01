<script setup>
// The parameters the task's next launch spends, read as the answers an
// operator looks for. `source` is the attempt they come from: the pending
// armed one, or — with nothing armed — the newest attempt, whose parameters a
// rerun or a repeating schedule reuses. So the card stays across the whole
// lifecycle instead of vanishing once the armed attempt launches.
//
// The raw object stays one click away: it is what to paste into a bug report,
// and a field this summary does not name yet still shows there.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Card from '../Card.vue'
import { agentLabel, branchLabel, skillLabel } from '../../utils/runParams.js'

const props = defineProps({
  source: { type: Object, required: true },
})
const { t } = useI18n()
const k = (key, args) => t(`pipeline.task_detail_view.next.${key}`, args || {})

const params = computed(() => props.source.params || {})

const phase = computed(() => {
  const status = props.source.status
  if (status === 'armed') return 'armed'
  return ['starting', 'running'].includes(status) ? 'current' : 'previous'
})

const rows = computed(() => {
  const p = params.value
  return [
    { key: 'agent', value: agentLabel(p, k('default')) },
    { key: 'effort', value: p.effort || '' },
    { key: 'skill', value: skillLabel(p), mono: true },
    { key: 'branch', value: branchLabel(p), mono: true },
    { key: 'permission', value: p.permission_mode || '', mono: true },
    { key: 'launch', value: p.launch || '' },
    { key: 'autorun', value: k(props.source.autorun ? 'yes' : 'no') },
  ].filter(r => r.value)
})

const raw = computed(() => JSON.stringify({ ...params.value, autorun: props.source.autorun }, null, 2))
</script>

<template>
  <Card data-testid="task-next-attempt" :data-phase="phase">
    <h2 class="card-header">{{ k(`title_${phase}`) }}</h2>
    <p v-if="phase !== 'armed'" class="tna-note" data-testid="task-next-note">
      {{ k(`note_${phase}`, { n: source.attempt }) }}
    </p>
    <dl class="tna-rows">
      <div v-for="row in rows" :key="row.key" class="tna-row" :data-testid="`task-next-${row.key}`">
        <dt>{{ k(row.key) }}</dt>
        <dd :class="{ 'tna-mono': row.mono }">{{ row.value }}</dd>
      </div>
    </dl>
    <details class="tna-raw" data-testid="task-next-raw">
      <summary>{{ k('raw') }}</summary>
      <pre class="td-params">{{ raw }}</pre>
    </details>
  </Card>
</template>

<style scoped>
.tna-note { margin: -0.25rem 0 0.5rem; font-size: 0.75rem; color: var(--color-fg-subtle); }
.tna-rows { display: flex; flex-direction: column; gap: 0.375rem; }
.tna-row { display: grid; grid-template-columns: 6.5rem minmax(0, 1fr); gap: 0.5rem; font-size: 0.8125rem; }
.tna-row dt { color: var(--color-fg-subtle); }
.tna-row dd { color: var(--color-fg); overflow-wrap: anywhere; }
.tna-mono { font-family: var(--font-mono, ui-monospace, monospace); font-size: 0.75rem; }
.tna-raw { margin-top: 0.625rem; font-size: 0.75rem; color: var(--color-fg-subtle); }
.tna-raw summary { cursor: pointer; }
.td-params {
    margin-top: 0.375rem;
    font-size: 0.75rem;
    font-family: var(--font-mono, ui-monospace, monospace);
    color: var(--color-fg-muted);
    background: var(--color-surface-2);
    padding: 0.75rem;
    border-radius: var(--radius-md);
    overflow-x: auto;
}
</style>

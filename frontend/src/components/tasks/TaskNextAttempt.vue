<script setup>
// The task's current launch parameters, read as the answers an operator looks
// for. One card, one title across the whole lifecycle: armed, running or
// settled, these are what the next launch spends.
//
// The raw object stays one click away: it is what to paste into a bug report,
// and a field this summary does not name yet still shows there.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import { agentLabel, branchLabel, skillLabel } from '../../utils/runParams.js'
import { TURN_OPTION_FIELDS, turnOptionLabel } from '../../utils/launchVocabulary.js'

const props = defineProps({
  source: { type: Object, required: true },
  // Arming is the one write that changes launch parameters, so editing them
  // is the arm sheet, offered only where the server accepts an arm.
  editable: { type: Boolean, default: false },
})
const emit = defineEmits(['edit'])
const { t } = useI18n()
const k = (key, args) => t(`pipeline.task_detail_view.next.${key}`, args || {})

const params = computed(() => props.source.params || {})

const rows = computed(() => {
  const p = params.value
  return [
    { key: 'agent', value: agentLabel(p, k('default')) },
    { key: 'effort', value: p.effort || '' },
    ...TURN_OPTION_FIELDS.filter(key => p[key]).map(key => ({
      key,
      label: t(`sessions.session_config.keys.${key}`),
      value: turnOptionLabel(t, key, p[key]),
    })),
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
  <Card data-testid="task-next-attempt">
    <div class="tna-head">
      <h2 class="card-header">{{ k('title') }}</h2>
      <Button v-if="editable" variant="ghost" size="sm" data-testid="task-next-edit" @click="emit('edit')">
        {{ k('edit') }}
      </Button>
    </div>
    <dl class="tna-rows">
      <div v-for="row in rows" :key="row.key" class="tna-row" :data-testid="`task-next-${row.key}`">
        <dt>{{ row.label || k(row.key) }}</dt>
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
.tna-head { display: flex; align-items: baseline; justify-content: space-between; gap: 0.5rem; }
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

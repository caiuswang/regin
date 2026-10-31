<script setup>
// The parameters the pending attempt will spend, read as the four answers an
// operator looks for. The raw object stays one click away: it is what to
// paste into a bug report, and a field this summary does not name yet still
// shows there.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Card from '../Card.vue'

const props = defineProps({
  armed: { type: Object, required: true },
})
const { t } = useI18n()

const params = computed(() => props.armed.params || {})

const skill = computed(() => {
  const s = params.value.skill
  if (!s?.name) return ''
  const also = s.also?.length ? ` +${s.also.length}` : ''
  return `/${s.name}${s.args ? ` ${s.args}` : ''}${also}`
})

const agent = computed(() => {
  const { provider, model } = params.value
  return [provider, model].filter(Boolean).join(' · ') || t('pipeline.task_detail_view.next.default')
})

const branch = computed(() => {
  const wt = params.value.worktree
  if (!wt?.branch) return ''
  return wt.base ? `${wt.branch} ← ${wt.base}` : wt.branch
})

const rows = computed(() => [
  { key: 'skill', value: skill.value, mono: true },
  { key: 'agent', value: agent.value },
  { key: 'branch', value: branch.value, mono: true },
  { key: 'autorun', value: t(`pipeline.task_detail_view.next.${props.armed.autorun ? 'yes' : 'no'}`) },
].filter(r => r.value))

const raw = computed(() => JSON.stringify({ ...params.value, autorun: props.armed.autorun }, null, 2))
</script>

<template>
  <Card data-testid="task-next-attempt">
    <h2 class="card-header">{{ t('pipeline.task_detail_view.next_attempt') }}</h2>
    <dl class="tna-rows">
      <div v-for="row in rows" :key="row.key" class="tna-row" :data-testid="`task-next-${row.key}`">
        <dt>{{ t(`pipeline.task_detail_view.next.${row.key}`) }}</dt>
        <dd :class="{ 'tna-mono': row.mono }">{{ row.value }}</dd>
      </div>
    </dl>
    <details class="tna-raw" data-testid="task-next-raw">
      <summary>{{ t('pipeline.task_detail_view.next.raw') }}</summary>
      <pre class="td-params">{{ raw }}</pre>
    </details>
  </Card>
</template>

<style scoped>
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

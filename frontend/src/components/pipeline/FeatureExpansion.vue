<script setup>
// An expanded feature row (1c): its active tasks and the defects blamed on it.
// Fix tasks get no section of their own: a live one is already an active task,
// and each defect row carries its fix's state. Read on expand, never on the page load.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import FeatureActiveTasks from './FeatureActiveTasks.vue'
import PlGlyph from './PlGlyph.vue'
import { defectRef } from '../../utils/pipelineFormat'
import { usePipelineCreate } from '../../composables/usePipelineCreate'
import { usePipelineLive } from '../../composables/usePipelineEvents'

const props = defineProps({
  feature: { type: Object, required: true },
  compact: { type: Boolean, default: false },
})

const { t } = useI18n()
const defects = ref([])
const loaded = ref(false)
const error = ref('')

async function load() {
  try {
    const d = await api.get(`/defects?feature_id=${props.feature.id}&with_fix_state=1&size=50`)
    defects.value = d.items || []
    error.value = ''
  } catch (e) {
    error.value = e?.message || String(e)
  } finally {
    loaded.value = true
  }
}
onMounted(load)
// A report filed from this row lands through the shell's dialog, so the
// push frame is what brings it into the list.
usePipelineLive(load)

const canWrite = computed(() => api.getStoredUser()?.role !== 'viewer')
const { openCreate } = usePipelineCreate()
// The row's project rides along only when the row carries one: a missing key
// would otherwise read as "No project" and override the shell's scope.
function prefill() {
  const f = props.feature
  const named = { id: f.id, title: f.title }
  if ('project_id' in f) named.project_id = f.project_id
  if ('project_name' in f) named.project_name = f.project_name
  return { feature: named }
}
const report = () => openCreate('defect', prefill())
const newTask = () => openCreate('task', prefill())

const open = computed(() => defects.value.filter(d => d.status === 'open'))
const shown = computed(() => (props.compact ? open.value : defects.value))

function stateOf(d) {
  if (d.status !== 'open') return { text: d.status, tone: 'muted' }
  if (d.fix_state === 'running') return { text: t('pipeline.feature_expansion.state.fix_running'), tone: 'agent' }
  if (d.fix_state && !['done', 'failed', 'archived'].includes(d.fix_state)) {
    return { text: t('pipeline.feature_expansion.state.fix_other', { state: d.fix_state }), tone: 'warning' }
  }
  return { text: t('pipeline.feature_expansion.state.open'), tone: 'danger' }
}
</script>

<template>
  <div class="fx" :class="{ 'fx--compact': compact }" data-pl-part="expansion" :data-pl-compact="compact ? '' : undefined" :data-testid="`feature-expansion-${feature.id}`">
    <FeatureActiveTasks v-if="!compact" :feature-id="feature.id">
      <template #actions>
        <Button
          v-if="canWrite" variant="ghost" size="sm" data-pl-part="key"
          :aria-label="t('pipeline.feature_expansion.new_task_aria', { title: feature.title })"
          :data-testid="`feature-expansion-new-task-${feature.id}`"
          @click="newTask"
        ><Icon name="plus" :size="12" /> {{ t('pipeline.feature_expansion.task') }}</Button>
      </template>
    </FeatureActiveTasks>
    <p v-if="!loaded" class="fx-muted" data-pl-part="note">{{ t('common.status.loading') }}</p>
    <p v-else-if="error" class="fx-muted" role="alert" data-pl-part="note">{{ error }}</p>
    <template v-else>
      <div class="fx-col">
        <div v-if="!compact" class="fx-head">
          <h3 class="fx-label" data-pl-part="section-label"><PlGlyph kind="defect.wild" />{{ t('pipeline.feature_expansion.blamed', { n: open.length }) }}</h3>
          <Button
            v-if="canWrite" variant="ghost" size="sm" data-pl-part="key"
            :aria-label="t('pipeline.feature_expansion.report_aria', { title: feature.title })"
            :data-testid="`feature-expansion-report-${feature.id}`"
            @click="report"
          ><Icon name="plus" :size="12" /> {{ t('pipeline.feature_expansion.report') }}</Button>
        </div>
        <p v-if="!shown.length" class="fx-muted" data-pl-part="note">{{ t('pipeline.feature_expansion.empty') }}</p>
        <ul class="fx-list">
          <li v-for="d in shown" :key="d.id" class="fx-item" :data-testid="`feature-defect-${d.id}`" data-pl-part="sub-row">
            <PlGlyph kind="defect.wild" />
            <router-link :to="`/defects/${d.id}`" class="fx-id focus-visible:outline-2 focus-visible:outline-blue-500" data-pl-part="row-id">{{ defectRef(d.id) }}</router-link>
            <span class="fx-text">{{ d.symptom }}</span>
            <span class="fx-state" :class="`text-tone-${stateOf(d).tone}`" data-pl-part="state" :data-tone="stateOf(d).tone">{{ stateOf(d).text }}</span>
          </li>
        </ul>
      </div>
    </template>
  </div>
</template>

<style scoped>
.fx { display: flex; flex-direction: column; gap: 0.9rem; padding: 0.25rem 0 0.5rem; }
.fx--compact { display: block; padding: 0; }
.fx-col { min-width: 0; display: flex; flex-direction: column; gap: 0.4rem; }
.fx-head { display: flex; align-items: center; justify-content: space-between; gap: 0.5rem; }
.fx-label {
    font-size: 10.5px; font-weight: 600; letter-spacing: 0.06em;
    text-transform: uppercase; color: var(--color-fg-faint);
}
.fx-list { display: flex; flex-direction: column; gap: 0.35rem; }
.fx-item {
    display: flex; align-items: center; gap: 0.5rem; min-width: 0;
    border: 1px solid var(--color-border); border-radius: var(--radius-lg);
    background: var(--color-surface); padding: 0.4rem 0.6rem; font-size: 12.5px;
}
[data-theme="dark"] .fx-item { background: var(--color-slate-50); border-color: transparent; }
.fx--compact .fx-item { border: 0; border-top: 1px solid var(--color-border-subtle); border-radius: 0; padding: 0.55rem 0; background: none; }
.fx-id { font-family: var(--font-mono, monospace); font-weight: 700; color: var(--color-fg); text-decoration: none; flex: none; }
.fx-text { flex: 1; min-width: 0; text-wrap: pretty; color: var(--color-fg); }
.fx--compact .fx-text { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.fx-state { flex: none; font-size: 11.5px; font-weight: 500; }
.fx-muted { font-size: 12px; color: var(--color-fg-muted); }
</style>

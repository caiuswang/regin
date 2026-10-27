<script setup>
import { ref, onMounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../utils/enumLabel.js'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Breadcrumb from '../components/Breadcrumb.vue'
import Button from '../components/ui/Button.vue'
import Select from '../components/ui/Select.vue'
import Input from '../components/ui/Input.vue'
import Textarea from '../components/ui/Textarea.vue'
import { useFlash } from '../composables/useFlash'
import { useConfirm } from '../composables/useConfirm'

const route = useRoute()
const router = useRouter()
const i18n = useI18n()
const { t } = i18n
const { flash } = useFlash()
const { confirm } = useConfirm()
const data = ref(null)
const loading = ref(true)

const editingMeta = ref(false)
const editSummary = ref('')
const editSeverity = ref('')
const editTriggers = ref('')
const editLayer = ref('')
const editGuide = ref('')

const editingSource = ref(false)
const editSourceCode = ref('')
const savingSource = ref(false)

const SEVERITY_OPTIONS = ['error', 'warn', 'warning', 'info']

function engineLabel() {
  return data.value?.engine?.kind || data.value?.rule?.engine_kind || data.value?.rule?.engine || 'rule'
}

function canEditMeta()   { return !!data.value?.rule?.capabilities?.can_edit_metadata }
function canEditSource() { return !!data.value?.rule?.capabilities?.can_edit_source }
function canDeleteRule() { return !!data.value?.rule?.capabilities?.can_delete }
function canShowSource() { return !!data.value?.rule?.capabilities?.can_show_source }
function canTestRun()    { return !!data.value?.rule?.capabilities?.can_test_run }

async function load() {
  data.value = await api.get(`/rules/${route.params.id}`)
  loading.value = false
}

onMounted(load)

function startEditingMeta() {
  editSummary.value = data.value.rule.summary || ''
  editSeverity.value = data.value.rule.severity || ''
  editTriggers.value = (data.value.rule.triggers || []).join(', ')
  editLayer.value = data.value.rule.layer || ''
  editGuide.value = data.value.rule.guide || ''
  editingMeta.value = true
}

async function saveMeta() {
  const result = await api.post(`/rules/${route.params.id}/update`, {
    summary: editSummary.value,
    severity: editSeverity.value,
    triggers: editTriggers.value,
    layer: editLayer.value,
    guide: editGuide.value,
  })
  if (!result.ok) { flash(result.msg || t('common.errors.failed_to_save'), 'error'); return }
  flash(result.msg)
  editingMeta.value = false
  await load()
}

function startEditingSource() {
  editSourceCode.value = data.value.source_snippet || ''
  editingSource.value = true
}

async function saveSource() {
  savingSource.value = true
  const result = await api.post(`/rules/${route.params.id}/update`, { source: editSourceCode.value })
  savingSource.value = false
  if (!result.ok) { flash(result.msg || t('common.errors.failed_to_save'), 'error'); return }
  flash(result.msg)
  editingSource.value = false
  await load()
}

async function deleteRule() {
  const ok = await confirm(t('guidance.rule_detail_view.delete_rule'), t('guidance.rule_detail_view.delete_confirm', { id: route.params.id }), true)
  if (!ok) return
  const result = await api.post(`/rules/${route.params.id}/delete`)
  if (!result.ok) { flash(result.msg || t('guidance.rule_detail_view.failed_to_delete'), 'error'); return }
  flash(result.msg)
  router.push('/rules')
}
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('guidance.rule_detail_view.loading') }}</div>
  <div v-else>
    <Breadcrumb :items="[
      { label: t('guidance.rule_detail_view.breadcrumb_rules'), to: '/rules' },
      { label: data.rule.layer, to: `/rules?by=layer` },
      { label: data.rule.id },
    ]" />

    <header class="page-header">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('guidance.rule_detail_view.eyebrow', { layer: data.rule.layer }) }}</div>
        <h1 class="page-title"><code class="cell-code text-base">{{ data.rule.id }}</code></h1>
        <p class="page-subtitle">{{ data.rule.summary }}</p>
      </div>
    </header>

    <Card>
      <div class="card-header-row">
        <h2 class="card-header">{{ t('guidance.rule_detail_view.metadata') }}</h2>
        <div v-if="!editingMeta && canEditMeta()">
          <Button variant="secondary" @click="startEditingMeta">{{ t('common.actions.edit') }}</Button>
        </div>
        <div v-else-if="editingMeta" class="flex gap-2">
          <Button variant="primary" @click="saveMeta">{{ t('common.actions.save') }}</Button>
          <Button variant="secondary" @click="editingMeta = false">{{ t('common.actions.cancel') }}</Button>
        </div>
      </div>

      <dl v-if="!editingMeta" class="meta-list">
        <dt>{{ t('guidance.rule_detail_view.layer') }}</dt><dd><code class="cell-code">{{ data.rule.layer }}</code></dd>
        <dt>{{ t('guidance.rule_detail_view.engine') }}</dt>
        <dd>
          <Badge color="gray" :label="engineLabel()" />
          <code class="cell-code ml-2">{{ data.rule.engine }}</code>
        </dd>
        <dt>{{ t('guidance.rule_detail_view.severity') }}</dt>
        <dd>
          <Badge v-if="data.rule.severity === 'error'" color="red" :label="enumLabel(i18n, 'severity', data.rule.severity)" />
          <Badge v-else-if="data.rule.severity === 'warn'" color="yellow" :label="enumLabel(i18n, 'severity', data.rule.severity)" />
          <span v-else class="text-slate-500">{{ enumLabel(i18n, 'severity', data.rule.severity) }}</span>
        </dd>
        <dt>{{ t('guidance.rule_detail_view.triggers') }}</dt>
        <dd>
          <code v-for="t in data.rule.triggers" :key="t" class="cell-code mr-1">{{ t }}</code>
        </dd>
        <dt>{{ t('guidance.rule_detail_view.pattern_guide') }}</dt>
        <dd>
          <router-link v-if="data.rule.guide_kind === 'pattern'" :to="`/patterns/${data.rule.guide}`"
            class="text-link focus-visible:outline-2 focus-visible:outline-blue-500">
            {{ data.rule.guide }}
          </router-link>
          <router-link v-else-if="data.rule.guide_kind === 'auto'" :to="`/skills/${data.rule.guide}`"
            class="text-link focus-visible:outline-2 focus-visible:outline-blue-500">
            {{ data.rule.guide }}
          </router-link>
          <span v-else class="text-slate-500">{{ data.rule.guide }}</span>
        </dd>
        <dt>{{ t('guidance.rule_detail_view.source_file') }}</dt><dd><code class="cell-code">{{ data.rule.source_file }}</code></dd>
      </dl>

      <div v-else class="grid grid-cols-1 sm:grid-cols-2 gap-3 max-w-2xl">
        <div>
          <label class="field-label">{{ t('guidance.rule_detail_view.summary') }}</label>
          <Input type="text" v-model="editSummary" :aria-label="t('guidance.rule_detail_view.summary')" />
        </div>
        <div>
          <label class="field-label">{{ t('guidance.rule_detail_view.severity') }}</label>
          <Select v-model="editSeverity" :options="SEVERITY_OPTIONS" block :aria-label="t('guidance.rule_detail_view.severity')"
            class="input" />
        </div>
        <div>
          <label class="field-label">{{ t('guidance.rule_detail_view.layer') }}</label>
          <Input type="text" v-model="editLayer" :aria-label="t('guidance.rule_detail_view.layer')" />
        </div>
        <div>
          <label class="field-label">{{ t('guidance.rule_detail_view.guide_procedure') }}</label>
          <Input type="text" v-model="editGuide" :aria-label="t('guidance.rule_detail_view.guide_procedure_aria')" />
        </div>
        <div class="col-span-2">
          <label class="field-label">{{ t('guidance.rule_detail_view.triggers_csv') }}</label>
          <Input type="text" v-model="editTriggers" :aria-label="t('guidance.rule_detail_view.triggers_csv')" />
        </div>
      </div>
    </Card>

    <Card v-if="canShowSource() && (data.source_snippet || editingSource)">
      <div class="card-header-row">
        <h2 class="card-header">{{ data.ui?.source_label || t('guidance.rule_detail_view.rule_source') }}</h2>
        <div v-if="!editingSource && canEditSource()">
          <Button variant="secondary" @click="startEditingSource">{{ t('common.actions.edit') }}</Button>
        </div>
        <div v-else-if="editingSource" class="flex gap-2">
          <Button variant="primary" :disabled="savingSource" @click="saveSource">
            {{ savingSource ? t('common.status.saving') : t('common.actions.save') }}
          </Button>
          <Button variant="secondary" @click="editingSource = false">{{ t('common.actions.cancel') }}</Button>
        </div>
      </div>
      <div v-if="editingSource">
        <Textarea v-model="editSourceCode" :rows="20" :aria-label="t('guidance.rule_detail_view.rule_source_code')"
          class="font-mono code-textarea" spellcheck="false" />
        <p class="text-xs text-slate-400 mt-1">{{ data.ui?.source_help }}</p>
      </div>
      <pre v-else class="code-block"><code>{{ data.source_snippet }}</code></pre>
    </Card>

    <Card>
      <h2 class="card-header">{{ t('guidance.rule_detail_view.how_it_runs') }}</h2>
      <p class="text-sm text-slate-600 mb-3">
        <strong>{{ t('guidance.rule_detail_view.automatic') }}</strong> {{ data.ui?.automatic_run_description }}
      </p>
      <template v-if="canTestRun() && data.engine?.invocation_hint">
        <p class="text-sm text-slate-600 mb-2"><strong>{{ t('guidance.rule_detail_view.run_this_check') }}</strong></p>
        <pre class="code-block"><code>cd &lt;repo-path&gt;
{{ data.engine.invocation_hint.replace('&lt;rule-id&gt;', data.rule.id) }}</code></pre>
      </template>
    </Card>

    <Card v-if="canDeleteRule()">
      <h2 class="card-header">{{ t('guidance.rule_detail_view.danger_zone') }}</h2>
      <p class="text-xs text-slate-500 mb-3">{{ t('guidance.rule_detail_view.danger_help') }}</p>
      <Button variant="danger" @click="deleteRule">
        {{ t('guidance.rule_detail_view.delete_rule') }}
      </Button>
    </Card>
  </div>
</template>

<style scoped>
.code-textarea {
    background: var(--color-slate-50);
    font-size: 0.8125rem;
    line-height: 1.5;
    min-height: 24rem;
}
</style>

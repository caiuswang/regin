<script setup>
import { ref, onMounted, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { translateOr } from '../i18n'
import api from '../api'
import Card from '../components/Card.vue'
import Badge from '../components/Badge.vue'
import Button from '../components/ui/Button.vue'
import SettingsHookInstallers from '../components/SettingsHookInstallers.vue'
import HookLifecycleDiagram from '../components/HookLifecycleDiagram.vue'
import ToggleSwitch from '../components/ToggleSwitch.vue'
import ListInput from '../components/ListInput.vue'
import SettingsRuleTriggers from '../components/SettingsRuleTriggers.vue'
import SettingsBlock from '../components/SettingsBlock.vue'
import SettingsProviders from '../components/SettingsProviders.vue'
import SettingsApiKeys from '../components/SettingsApiKeys.vue'
import SettingsExtensions from '../components/SettingsExtensions.vue'
import GradeAspectsConfig from '../components/GradeAspectsConfig.vue'
import NotificationPrefsCard from '../components/notifications/NotificationPrefsCard.vue'
import LocaleSwitcher from '../components/LocaleSwitcher.vue'
import { useFlash } from '../composables/useFlash'
import { useFeatures } from '../composables/useFeatures'
import { useConfirm } from '../composables/useConfirm'
import { useTabRoute } from '../composables/useTabRoute'
import { fmtLocalDateTime } from '../utils/time.js'

const i18n = useI18n()
const { t, n: fmtNumber } = i18n

// Server-sent chrome (config descriptions, hook handler copy): translated by
// stable key, the server's text when no locale carries it.
function configDescription(s) {
  return translateOr(i18n, `shell.settings_schema.${s.key}`, s.description)
}
function handlerText(h, part) {
  return translateOr(i18n, `shell.hook_handlers.${h.name}.${part}`, h[part])
}
function kindLabel(kind) {
  return translateOr(i18n, `shell.hook_kinds.${kind}`, kind)
}
const { flash } = useFlash()
const { refresh: refreshFeatures } = useFeatures()
const { confirm } = useConfirm()
const currentUser = api.getStoredUser ? api.getStoredUser() : null
const isAdmin = computed(() => currentUser?.role === 'admin')

function coerceBool(v) {
  if (typeof v === 'boolean') return v
  if (typeof v === 'number') return v !== 0
  if (typeof v === 'string') return ['true', '1', 'yes', 'on'].includes(v.trim().toLowerCase())
  return false
}
const settings = ref([])
const formData = ref({})
const loading = ref(true)

const hooks = ref({})
const providerHandlers = ref({})
const providerConfigPaths = ref({})
const providerSupportedEvents = ref({})
const selectedProvider = ref('claude')
const handlerLoading = ref({})

const SECTIONS = ['config', 'providers', 'hooks', 'install', 'triggers', 'agent-memory', 'agent-messages', 'agent-bridge', 'agent-sdk', 'tasks', 'task-integrations', 'archive', 'topic-evolution', 'grading', 'api-keys', 'extensions', 'debug']
const activeSection = useTabRoute({ param: 'section', default: 'config', valid: SECTIONS })

// ── Nested settings blocks (Agent Memory, Agent Messages) ──────
// Keyed by API name → { fields, form, saving }. One reactive bag + one set
// of generic load/save fns keeps this already-large view's top-level surface
// area flat no matter how many blocks are added.
const blocks = ref({})

const BLOCK_META = {
  'agent-memory': {
    title: 'shell.settings.blocks.agent_memory.title',
    description: 'shell.settings.blocks.agent_memory.description',
  },
  'agent-messages': {
    title: 'shell.settings.blocks.agent_messages.title',
    description: 'shell.settings.blocks.agent_messages.description',
  },
  'agent-bridge': {
    title: 'shell.settings.blocks.agent_bridge.title',
    description: 'shell.settings.blocks.agent_bridge.description',
  },
  'agent-sdk': {
    title: 'shell.settings.blocks.agent_sdk.title',
    description: 'shell.settings.blocks.agent_sdk.description',
  },
  'tasks': {
    title: 'shell.settings.blocks.tasks.title',
    description: 'shell.settings.blocks.tasks.description',
  },
  'task-integrations': {
    title: 'shell.settings.blocks.task_integrations.title',
    description: 'shell.settings.blocks.task_integrations.description',
  },
  'archive': {
    title: 'shell.settings.blocks.archive.title',
    description: 'shell.settings.blocks.archive.description',
  },
  'topic-evolution': {
    title: 'shell.settings.blocks.topic_evolution.title',
    description: 'shell.settings.blocks.topic_evolution.description',
  },
}

// ── Rule trigger thresholds section ────────────────────────────
const triggerThresholds = ref(null)            // last known persisted values
const triggerThresholdsForm = ref(null)        // edited form copy
const triggerStats = ref(null)                 // {total, oldest_at, distinct_rules}
const triggerPreview = ref(null)               // {noisy, dead, active, configured} after save
const triggerSaving = ref(false)
const triggerResetting = ref(false)

// Retention policy — `0` means wipe everything; positive N means
// delete rows older than N days. Matches the windows returned by
// /api/triggers/stats.older_than (7, 30, 90, 365).
const triggerResetPolicy = ref(0)
const TRIGGER_RESET_OPTIONS = [
  { value: 7,   label: 'shell.settings.reset_options.older_7_days' },
  { value: 30,  label: 'shell.settings.reset_options.older_30_days' },
  { value: 90,  label: 'shell.settings.reset_options.older_90_days' },
  { value: 365, label: 'shell.settings.reset_options.older_1_year' },
  { value: 0,   label: 'shell.settings.reset_options.all_time' },
]
const triggerResetOptions = computed(() => TRIGGER_RESET_OPTIONS.map(o => ({ ...o, label: t(o.label) })))

async function loadTriggerSettings() {
  const [thresh, stats] = await Promise.all([
    api.get('/settings/rule-triggers/thresholds'),
    api.get('/triggers/stats'),
  ])
  triggerThresholds.value = thresh
  triggerThresholdsForm.value = { ...thresh }
  triggerStats.value = stats
}

async function saveTriggerThresholds() {
  triggerSaving.value = true
  try {
    const res = await api.put(
      '/settings/rule-triggers/thresholds',
      triggerThresholdsForm.value,
    )
    if (!res.ok) {
      flash(res.errors ? res.errors.join('; ') : t('common.errors.failed_to_save'), 'error')
      return
    }
    triggerThresholds.value = res.thresholds
    flash(t('shell.settings.flash.thresholds_saved'))
    // Re-fetch the rule list to surface drift in the inline preview.
    const list = await api.get('/triggers/rules')
    triggerPreview.value = list.kpis
  } finally {
    triggerSaving.value = false
  }
}

function onSelectTriggers() {
  activeSection.value = 'triggers'
}

async function loadBlock(name) {
  const data = await api.get(`/settings/${name}`)
  const fields = data.fields || []
  const form = {}
  for (const f of fields) form[f.key] = f.value
  blocks.value = {
    ...blocks.value,
    [name]: { fields, form, saving: false, warnings: data.warnings || [] },
  }
}

function onSelectBlock(name) {
  activeSection.value = name
}

async function saveBlock(name) {
  const b = blocks.value[name]
  if (!b) return
  b.saving = true
  try {
    const res = await api.put(`/settings/${name}`, b.form)
    if (!res.ok) {
      flash(res.errors ? res.errors.join('; ') : (res.error || t('common.errors.failed_to_save')), 'error')
      return
    }
    flash(t('shell.settings.flash.block_saved', { label: t(BLOCK_META[name].title) }))
    await loadBlock(name)
  } finally {
    b.saving = false
  }
}

// Rows that would be deleted at the currently-selected policy.
// `older_than` is a {7: N, 30: N, 90: N, 365: N} map from /stats;
// policy=0 (All time) just shows the grand total.
const triggerResetCount = computed(() => {
  if (!triggerStats.value) return 0
  const p = triggerResetPolicy.value
  if (p === 0) return triggerStats.value.total ?? 0
  return triggerStats.value.older_than?.[p] ?? 0
})

const triggerResetLabel = computed(() => t(
  TRIGGER_RESET_OPTIONS.find(o => o.value === triggerResetPolicy.value)?.label
  || 'shell.settings.reset_options.all_time',
))

async function resetTriggerLog() {
  const policy = triggerResetPolicy.value
  const n = triggerResetCount.value
  const scope = policy === 0
    ? t('shell.settings.reset_confirm.scope_all')
    : t('shell.settings.reset_confirm.scope_older', policy)
  const ok = await confirm(
    t('shell.settings.reset_confirm.title'),
    t('shell.settings.reset_confirm.message', { scope, count: fmtNumber(n) }),
    true,
  )
  if (!ok) return
  triggerResetting.value = true
  try {
    const body = policy > 0 ? { older_than_days: policy } : {}
    const res = await api.post('/triggers/reset', body)
    if (!res.ok) {
      flash(res.msg || res.error || t('shell.settings.flash.reset_log_failed'), 'error')
      return
    }
    flash(t('shell.settings.flash.triggers_cleared', { n: fmtNumber(res.cleared ?? 0) }))
    await loadTriggerSettings()
  } finally {
    triggerResetting.value = false
  }
}

async function loadHookState() {
  hooks.value = await api.get('/hooks')
  const providers = hooks.value.providers || []
  if (providers.length && !providers.some(p => p.id === selectedProvider.value)) {
    selectedProvider.value = providers[0].id
  }
  for (const provider of providers) {
    const data = await api.get(`/hooks/handlers?provider=${encodeURIComponent(provider.id)}`)
    providerHandlers.value[provider.id] = data.handlers || []
    providerConfigPaths.value[provider.id] = data.config_path || ''
    providerSupportedEvents.value[provider.id] = data.supported_events || []
  }
}

onMounted(async () => {
  settings.value = await api.get('/settings')
  for (const s of settings.value) {
    if (s.is_list) formData.value[s.key] = [...s.value]
    else if (s.is_bool) formData.value[s.key] = coerceBool(s.value)
    else formData.value[s.key] = s.value
  }
  await loadHookState()
  loading.value = false
})

async function toggleHandler(name) {
  const providerId = selectedProvider.value
  const key = `${providerId}:${name}`
  handlerLoading.value[key] = true
  const result = await api.post(`/hooks/handlers/${name}/toggle?provider=${encodeURIComponent(providerId)}`)
  if (!result.ok) {
    flash(result.msg || t('shell.settings.flash.toggle_failed'), 'error')
    handlerLoading.value[key] = false
    return
  }
  flash(t(result.enabled ? 'shell.settings.flash.handler_enabled' : 'shell.settings.flash.handler_disabled', { name }))
  const h = (providerHandlers.value[providerId] || []).find(x => x.name === name)
  if (h) h.enabled = result.enabled
  handlerLoading.value[key] = false
}

async function setHandlerPriority({ name, priority }) {
  const providerId = selectedProvider.value
  const result = await api.post(
    `/hooks/handlers/${name}/priority?provider=${encodeURIComponent(providerId)}`,
    { priority },
  )
  if (!result.ok) {
    flash(result.msg || t('shell.settings.flash.priority_failed'), 'error')
  } else {
    flash(t('shell.settings.flash.priority_set', { name, priority: result.priority ?? priority }))
  }
  // Refetch unconditionally so the input field re-syncs with the
  // canonical value on disk (success → confirms write, failure →
  // resets a rejected typo back to what the server believes).
  const data = await api.get(`/hooks/handlers?provider=${encodeURIComponent(providerId)}`)
  providerHandlers.value[providerId] = data.handlers || []
  providerConfigPaths.value[providerId] = data.config_path || ''
}

async function resetHandlerPriority(name) {
  const providerId = selectedProvider.value
  const result = await api.post(
    `/hooks/handlers/${name}/reset-priority?provider=${encodeURIComponent(providerId)}`,
  )
  if (!result.ok) {
    flash(result.msg || t('shell.settings.flash.reset_failed'), 'error')
    return
  }
  flash(t('shell.settings.flash.priority_reset', { name }))
  const data = await api.get(`/hooks/handlers?provider=${encodeURIComponent(providerId)}`)
  providerHandlers.value[providerId] = data.handlers || []
  providerConfigPaths.value[providerId] = data.config_path || ''
}

const hookProviders = computed(() => hooks.value.providers || [])

const handlers = computed(() => providerHandlers.value[selectedProvider.value] || [])

const configPath = computed(() => providerConfigPaths.value[selectedProvider.value] || '')

const handlersByEvent = computed(() => {
  const groups = {}
  for (const h of handlers.value) {
    for (const ev of h.events) {
      if (!groups[ev]) groups[ev] = []
      groups[ev].push(h)
    }
  }
  for (const ev of Object.keys(groups)) {
    groups[ev].sort((a, b) => a.priority - b.priority || a.name.localeCompare(b.name))
  }
  return groups
})

const enabledHandlerCount = computed(() => handlers.value.filter(h => h.enabled).length)

async function save() {
  const result = await api.post('/settings', formData.value)
  if (!result.ok) { flash(result.msg || t('shell.settings.flash.save_settings_failed'), 'error'); return }
  flash(t('shell.settings.flash.settings_saved'))
  await refreshFeatures()
}

const showDiagram = ref(false)

const debugPayloads = ref([])
const debugPayloadsLoading = ref(false)

async function fetchDebugPayloads() {
  debugPayloadsLoading.value = true
  const data = await api.get(`/debug-hook-payloads?provider=${encodeURIComponent(selectedProvider.value)}`)
  debugPayloads.value = data.payloads || []
  debugPayloadsLoading.value = false
}

// Lazy-load each section's data the first time it becomes active — driven off
// the route-backed `activeSection`, so a deep link (e.g. /settings?section=triggers)
// loads exactly like clicking the sidebar item. selectedProvider is watched too
// so switching providers re-fetches the debug payloads.
watch([activeSection, selectedProvider], ([section]) => {
  if (section === 'triggers') {
    if (triggerThresholds.value == null) loadTriggerSettings()
  } else if (BLOCK_META[section]) {
    if (!blocks.value[section]) loadBlock(section)
  } else if (section === 'debug') {
    fetchDebugPayloads()
  }
}, { immediate: true })
</script>

<template>
  <div v-if="loading" class="empty-state">{{ t('shell.settings.loading') }}</div>
  <div v-else>
    <!-- Sticky page header: pins the title to the top of `.content-scroll`
         so it stays visible while scrolling a long section. Negative margins
         + matching padding extend the opaque bg over the scroll padding;
         `-top-6`/`-top-4` covers `.content-scroll`'s padding-top. Mirrors the
         sticky-header recipe in TriggersRawView. Sits at z-20, below the
         flash banner (z-sticky/30) so a "Saved" response still reads on top. -->
    <header class="page-header sticky -top-4 lg:-top-6 z-20 bg-white -mx-4 -mt-4 px-4 pt-4 lg:-mx-8 lg:-mt-6 lg:px-8 lg:pt-6 pb-3 border-b border-slate-200 shadow-[0_2px_4px_-2px_rgba(15,23,42,0.06)]">
      <div class="page-header-text">
        <div class="page-eyebrow">{{ t('shell.settings.eyebrow') }}</div>
        <h1 class="page-title">{{ t('shell.settings.title') }}</h1>
        <p class="page-subtitle">{{ t('shell.settings.subtitle') }}</p>
      </div>
    </header>
  <div class="sv-layout">

    <!-- Sidebar -->
    <aside class="sv-sidebar">
      <div class="sv-sidebar-heading">{{ t('shell.settings.title') }}</div>
      <nav class="sv-nav">
        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'config' }"
          @click="activeSection = 'config'"
        >
          {{ t('shell.settings.nav.config') }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'providers' }"
          @click="activeSection = 'providers'"
        >
          {{ t('shell.settings.nav.providers') }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'hooks' }"
          @click="activeSection = 'hooks'"
        >
          <span class="flex-1 text-left">{{ t('shell.settings.nav.hooks') }}</span>
          <span v-if="enabledHandlerCount" class="sv-pill">{{ enabledHandlerCount }}</span>
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'install' }"
          @click="activeSection = 'install'"
        >
          {{ t('shell.settings.nav.install') }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'triggers' }"
          @click="onSelectTriggers"
        >
          {{ t('shell.settings.nav.triggers') }}
        </button>

        <!-- One entry per BLOCK_META key: each is a generic settings block
             rendered by the same SettingsBlock further down, so the nav item
             needs nothing but the key and its title. -->
        <button
          v-for="key in Object.keys(BLOCK_META)"
          :key="key"
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === key }"
          @click="onSelectBlock(key)"
        >
          {{ t(BLOCK_META[key].title) }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'grading' }"
          @click="activeSection = 'grading'"
        >
          {{ t('shell.settings.nav.grading') }}
        </button>

        <!-- Minting a credential that authenticates without a login is an
             admin act (the /api/api-keys routes are require_role('admin')), so
             the entry is admin-only. The section itself still renders its own
             refusal for a deep link, since hiding a button is not a guard. -->
        <button
          v-if="isAdmin"
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'api-keys' }"
          data-testid="settings-nav-api-keys"
          @click="activeSection = 'api-keys'"
        >
          {{ t('shell.settings.nav.api_keys') }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'extensions' }"
          data-testid="settings-nav-extensions"
          @click="activeSection = 'extensions'"
        >
          {{ t('shell.settings.nav.extensions') }}
        </button>

        <button
          type="button"
          class="sv-nav-item focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
          :class="{ active: activeSection === 'debug' }"
          @click="activeSection = 'debug'"
        >
          {{ t('shell.settings.nav.debug') }}
        </button>
      </nav>
    </aside>

    <!-- Content pane -->
    <div class="sv-content">

      <!-- Configuration -->
      <template v-if="activeSection === 'config'">
        <div class="sv-section-header">
          <h2 class="sv-section-title">{{ t('shell.settings.nav.config') }}</h2>
          <p class="sv-section-desc">{{ t('shell.settings.config.desc') }}</p>
        </div>

        <div class="sv-group mb-6" data-testid="settings-appearance">
          <div class="sv-group-label">{{ t('shell.settings.appearance_title') }}</div>
          <Card>
            <LocaleSwitcher />
          </Card>
        </div>

        <div class="sv-group">
          <div class="sv-group-label">{{ t('shell.settings.config.team_label') }}</div>
          <p class="sv-group-meta">{{ t('shell.settings.config.team_meta') }}</p>
          <Card :no-padding="true">
            <table class="tbl">
              <thead><tr><th>{{ t('shell.settings.config.col_setting') }}</th><th>{{ t('shell.settings.config.col_value') }}</th><th>{{ t('shell.settings.config.col_default') }}</th></tr></thead>
              <tbody>
                <tr v-for="s in settings.filter(s => s.scope === 'shared')" :key="s.key">
                  <td>
                    <div class="font-medium text-gray-900">{{ s.key }}</div>
                    <div class="text-xs text-gray-400 mt-0.5">{{ configDescription(s) }}</div>
                  </td>
                  <td>
                    <ListInput v-if="s.is_list" v-model="formData[s.key]" />
                    <ToggleSwitch v-else-if="s.is_bool" v-model="formData[s.key]" :aria-label="s.key" />
                    <input v-else type="text" v-model="formData[s.key]" :aria-label="s.key" :placeholder="String(s.default)"
                           class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-full focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                  </td>
                  <td class="text-xs text-gray-400">
                    <code class="text-xs">{{ s.is_list ? s.default.join(', ') : s.default }}</code>
                    <Badge v-if="s.overridden" color="blue" :label="t('shell.settings.config.overridden')" class="ml-1" />
                  </td>
                </tr>
              </tbody>
            </table>
          </Card>
        </div>

        <div class="sv-group mt-6">
          <div class="sv-group-label">{{ t('shell.settings.config.local_label') }}</div>
          <p class="sv-group-meta">{{ t('shell.settings.config.local_meta') }}</p>
          <Card :no-padding="true">
            <table class="tbl">
              <thead><tr><th>{{ t('shell.settings.config.col_setting') }}</th><th>{{ t('shell.settings.config.col_value') }}</th><th>{{ t('shell.settings.config.col_default') }}</th></tr></thead>
              <tbody>
                <tr v-for="s in settings.filter(s => s.scope === 'local')" :key="s.key">
                  <td>
                    <div class="font-medium text-gray-900">{{ s.key }}</div>
                    <div class="text-xs text-gray-400 mt-0.5">{{ configDescription(s) }}</div>
                  </td>
                  <td>
                    <ListInput v-if="s.is_list" v-model="formData[s.key]" />
                    <ToggleSwitch v-else-if="s.is_bool" v-model="formData[s.key]" :aria-label="s.key" />
                    <input v-else type="text" v-model="formData[s.key]" :aria-label="s.key" :placeholder="String(s.default)"
                           class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-full focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500">
                  </td>
                  <td class="text-xs text-gray-400">
                    <code class="text-xs">{{ s.is_list ? s.default.join(', ') : s.default }}</code>
                    <Badge v-if="s.overridden" color="blue" :label="t('shell.settings.config.overridden')" class="ml-1" />
                  </td>
                </tr>
              </tbody>
            </table>
          </Card>
        </div>

        <div class="mt-5 flex items-center gap-3">
          <Button variant="primary" @click="save">{{ t('shell.settings.config.save') }}</Button>
        </div>
      </template>

      <!-- Providers -->
      <template v-else-if="activeSection === 'providers'">
        <SettingsProviders />
      </template>

      <!-- Grading: aspects the deep judge weighs + the default judge provider. -->
      <template v-else-if="activeSection === 'grading'">
        <GradeAspectsConfig />
      </template>

      <!-- API keys -->
      <template v-else-if="activeSection === 'api-keys'">
        <SettingsApiKeys />
      </template>

      <template v-else-if="activeSection === 'extensions'">
        <SettingsExtensions />
      </template>

      <!-- Rule Triggers -->
      <template v-else-if="activeSection === 'triggers'">
        <SettingsRuleTriggers
          :is-admin="isAdmin"
          :thresholds-form="triggerThresholdsForm"
          :saving="triggerSaving"
          :preview="triggerPreview"
          :stats="triggerStats"
          v-model:reset-policy="triggerResetPolicy"
          :reset-options="triggerResetOptions"
          :resetting="triggerResetting"
          :reset-count="triggerResetCount"
          :reset-label="triggerResetLabel"
          @save-thresholds="saveTriggerThresholds"
          @reset-log="resetTriggerLog"
        />
      </template>

      <!-- Nested settings blocks (Agent Memory, Agent Messages) -->
      <template v-else-if="BLOCK_META[activeSection]">
        <SettingsBlock
          :block="activeSection"
          :title="t(BLOCK_META[activeSection].title)"
          :description="t(BLOCK_META[activeSection].description)"
          :fields="blocks[activeSection]?.fields || []"
          :form="blocks[activeSection]?.form || null"
          :saving="blocks[activeSection]?.saving || false"
          :warnings="blocks[activeSection]?.warnings || []"
          @save="saveBlock(activeSection)"
        />
        <NotificationPrefsCard v-if="activeSection === 'agent-messages'" />
      </template>

      <!-- Hook Handlers -->
      <template v-else-if="activeSection === 'hooks'">
        <div class="sv-section-header">
          <div class="flex items-start justify-between gap-3">
            <h2 class="sv-section-title">{{ t('shell.settings.nav.hooks') }}</h2>
            <!-- Diagram toggle lives in the section header as a view
                 switcher, intentionally separate from the per-provider
                 tab row below. Diagram contents *are* provider-aware
                 (they read whatever provider's handlers are selected),
                 but the toggle itself is section-scoped, not per-tab. -->
            <button
              type="button"
              class="sv-view-toggle focus-visible:ring-2 focus-visible:ring-blue-500 focus-visible:ring-offset-1"
              :class="{ 'is-active': showDiagram }"
              :aria-pressed="showDiagram"
              @click="showDiagram = !showDiagram"
            >
              <span aria-hidden="true">⊞</span>
              {{ showDiagram ? t('shell.settings.hooks.hide_diagram') : t('shell.settings.hooks.show_diagram') }}
            </button>
          </div>
          <p class="sv-section-desc">{{ t('shell.settings.hooks.desc') }}</p>
        </div>

        <div class="flex flex-wrap gap-2 mb-4">
          <Button
            v-for="provider in hookProviders"
            :key="provider.id"
            size="sm"
            :variant="selectedProvider === provider.id ? 'primary' : 'secondary'"
            @click="selectedProvider = provider.id"
          >
            {{ provider.name }}
          </Button>
        </div>

        <div v-if="showDiagram" class="mb-6">
          <HookLifecycleDiagram
            :handlers="handlers"
            :handlers-by-event="handlersByEvent"
            :handler-loading="handlerLoading"
            :selected-provider="selectedProvider"
            :supported-events="providerSupportedEvents[selectedProvider] || []"
            @toggle-handler="toggleHandler"
            @set-priority="setHandlerPriority"
            @reset-priority="resetHandlerPriority"
          />
        </div>

        <Card v-if="configPath" class="mb-4">
          <div class="flex items-start justify-between gap-4">
            <div class="min-w-0">
              <h3 class="text-sm font-semibold text-gray-800">{{ t('shell.settings.hooks.persistence_title') }}</h3>
              <div class="text-xs text-gray-500 mt-0.5 break-all"><code>{{ configPath }}</code></div>
              <i18n-t keypath="shell.settings.hooks.persistence_body" tag="p" scope="global" class="text-xs text-gray-500 mt-2 leading-snug">
                <template #code><code>python -m hook_manager</code></template>
              </i18n-t>
            </div>
            <Badge color="gray" label="JSON" />
          </div>
        </Card>

        <p v-if="!handlers.some(h => h.wired)" class="text-sm text-amber-700 mb-4">
          {{ t('shell.settings.hooks.not_installed', { provider: hookProviders.find(p => p.id === selectedProvider)?.name || selectedProvider }) }}
        </p>

        <Card :no-padding="true">
          <table class="tbl">
            <thead><tr><th>{{ t('shell.settings.hooks.col_handler') }}</th><th>{{ t('shell.settings.hooks.col_events') }}</th><th>{{ t('shell.settings.hooks.col_kind') }}</th><th class="text-right">{{ t('shell.settings.hooks.col_status') }}</th></tr></thead>
            <tbody>
              <tr v-for="h in handlers" :key="h.name">
                <td>
                  <div class="font-medium text-gray-900">{{ handlerText(h, 'label') }}</div>
                  <div v-if="h.summary" class="text-xs text-gray-500 mt-0.5">{{ handlerText(h, 'summary') }}</div>
                  <div class="text-xs text-gray-400 mt-1"><code>{{ h.name }}</code> {{ t('shell.settings.hooks.priority', { priority: h.priority }) }}</div>
                </td>
                <td class="text-xs text-gray-600">
                  <div>{{ h.events.join(', ') }}</div>
                  <div v-if="h.wired_events?.length" class="text-gray-500 mt-0.5">{{ t('shell.settings.hooks.installed_on', { events: h.wired_events.join(', ') }) }}</div>
                  <div v-if="h.match_hint" class="text-gray-400 mt-0.5">{{ handlerText(h, 'match_hint') }}</div>
                </td>
                <td>
                  <Badge :color="h.kind === 'gate' ? 'red' : h.kind === 'notify' ? 'purple' : h.kind === 'enrich' ? 'blue' : 'gray'" :label="kindLabel(h.kind)" />
                </td>
                <td class="text-right">
                  <div class="inline-flex justify-end w-full">
                    <ToggleSwitch
                      :model-value="h.enabled"
                      :loading="handlerLoading[`${selectedProvider}:${h.name}`]"
                      :disabled="!h.wired"
                      :on-label="t('common.status.enabled')"
                      :off-label="h.wired ? t('common.status.disabled') : t('shell.settings.hooks.not_wired')"
                      @change="toggleHandler(h.name)"
                    />
                  </div>
                </td>
              </tr>
            </tbody>
          </table>
        </Card>
      </template>

      <!-- Hook Installers -->
      <template v-else-if="activeSection === 'install'">
        <SettingsHookInstallers :providers="hookProviders" :reload="loadHookState" />
      </template>

      <!-- Payload Debugger -->
      <template v-else-if="activeSection === 'debug'">
        <div class="sv-section-header">
          <h2 class="sv-section-title">{{ t('shell.settings.nav.debug') }}</h2>
          <p class="sv-section-desc">{{ t('shell.settings.debug.desc') }}</p>
        </div>

        <div class="flex items-center gap-3 mb-4">
          <Button variant="secondary" size="sm" @click="fetchDebugPayloads">{{ t('shell.settings.debug.refresh') }}</Button>
          <span v-if="debugPayloadsLoading" class="text-xs text-gray-400">{{ t('shell.settings.debug.loading') }}</span>
          <span v-else-if="debugPayloads.length" class="text-xs text-gray-400">{{ t('shell.settings.debug.entries', { count: debugPayloads.length }) }}</span>
        </div>

        <div v-if="debugPayloads.length" class="space-y-2">
          <Card v-for="entry in debugPayloads.slice().reverse()" :key="entry.received_at" class="text-xs">
            <div class="flex items-center gap-2 mb-1">
              <Badge :color="entry.payload?.hook_event_name === 'UserPromptSubmit' ? 'purple' : 'blue'" :label="entry.payload?.hook_event_name || t('shell.settings.debug.unknown')" />
              <span class="text-gray-400">{{ fmtLocalDateTime(entry.received_at) }}</span>
            </div>
            <pre class="bg-gray-50 p-2 rounded overflow-x-auto text-[11px]"><code>{{ JSON.stringify(entry.payload, null, 2) }}</code></pre>
          </Card>
        </div>
        <div v-else class="text-sm text-slate-400">{{ t('shell.settings.debug.empty') }}</div>
      </template>

    </div>
  </div>
  </div>
</template>

<style scoped>
.sv-layout {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: 0;
  border: 1px solid var(--color-slate-100);
  border-radius: 0.875rem;
  overflow: hidden;
  background: var(--color-white);
  min-height: 480px;
  box-shadow: 0 1px 2px rgba(15, 23, 42, 0.03);
}
.sv-sidebar {
  border-right: 1px solid var(--color-slate-100);
  padding: 1.25rem 0.75rem;
  background: var(--color-slate-50);
}
.sv-sidebar-heading {
  font-size: 0.625rem;
  font-weight: 600;
  text-transform: uppercase;
  letter-spacing: 0.08em;
  color: var(--color-slate-400);
  padding: 0 0.75rem;
  margin-bottom: 0.625rem;
}
.sv-nav {
  display: flex;
  flex-direction: column;
  gap: 0.125rem;
}
.sv-nav-item {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  width: 100%;
  padding: 0.5rem 0.75rem;
  border-radius: 0.625rem;
  font-size: 0.8125rem;
  color: var(--color-slate-600);
  background: none;
  border: none;
  cursor: pointer;
  transition: background-color 150ms, color 150ms;
  text-align: left;
}
.sv-nav-item:hover {
  background: var(--color-slate-200);
  color: var(--color-slate-900);
}
.sv-nav-item.active {
  background: linear-gradient(135deg, var(--color-blue-800), var(--color-blue-500));
  color: #fff;
  font-weight: 500;
  box-shadow: 0 4px 12px rgba(30, 64, 175, 0.2);
}
.sv-pill {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 1.25rem;
  height: 1.25rem;
  padding: 0 0.375rem;
  border-radius: 9999px;
  background: var(--color-slate-100);
  font-size: 0.625rem;
  font-weight: 600;
  color: var(--color-slate-500);
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
}
.sv-pill-green { background: var(--color-green-100); color: var(--color-green-700); }
.sv-pill-red   { background: var(--color-red-100); color: var(--color-red-700); }
.sv-pill-gray  { background: var(--color-slate-100); color: var(--color-slate-400); }
.sv-nav-item.active .sv-pill { background: rgba(255, 255, 255, 0.2); color: #fff; }
.sv-content {
  padding: 1.75rem 2rem;
  min-width: 0;
  overflow: auto;
}
.sv-view-toggle {
  display: inline-flex;
  align-items: center;
  gap: 0.375rem;
  padding: 0.25rem 0.625rem;
  border: 1px solid var(--color-slate-200);
  border-radius: 0.375rem;
  background: var(--color-white);
  font-size: 0.75rem;
  color: var(--color-slate-600);
  cursor: pointer;
  transition: background-color 0.12s, border-color 0.12s, color 0.12s;
  white-space: nowrap;
}
.sv-view-toggle:hover {
  border-color: var(--color-slate-300);
  color: var(--color-slate-800);
}
.sv-view-toggle.is-active {
  border-color: var(--color-blue-600);
  background: var(--color-blue-50);
  color: var(--color-blue-700);
}
.sv-view-toggle:focus-visible {
  outline: 2px solid var(--color-blue-600);
  outline-offset: 2px;
}
@media (max-width: 1023px) {
  .sv-layout { grid-template-columns: 1fr; }
  .sv-sidebar {
    min-width: 0;
    border-right: 0;
    border-bottom: 1px solid var(--color-slate-100);
    padding: 0.75rem;
  }
  .sv-nav {
    flex-direction: row;
    overflow-x: auto;
    gap: 0.25rem;
  }
  .sv-nav-item { width: auto; flex: 0 0 auto; white-space: nowrap; }
  .sv-content { padding: 1rem; }
}
</style>

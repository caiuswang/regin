<script setup>
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api'
import Card from './Card.vue'
import Badge from './Badge.vue'
import HookCard from './HookCard.vue'
import { useFlash } from '../composables/useFlash'

// `reload` is a function prop rather than an event because the card must stay
// disabled until the refetched state lands — an emit cannot be awaited, so the
// buttons would re-enable for a tick still showing pre-refresh state.
const props = defineProps({
  providers: { type: Array, default: () => [] },
  reload: { type: Function, required: true },
})

const { t } = useI18n()
const { flash } = useFlash()
const hooksLoading = ref({})

const hookDefinitions = [
  {
    key: 'hook_manager',
    titleKey: 'shell.settings_hook_installers.hook_manager.title',
    subtitleKey: 'shell.settings_hook_installers.hook_manager.subtitle',
    descriptionKey: 'shell.settings_hook_installers.hook_manager.description',
  },
  {
    key: 'debug',
    titleKey: 'shell.settings_hook_installers.debug.title',
    subtitleKey: 'shell.settings_hook_installers.debug.subtitle',
    descriptionKey: 'shell.settings_hook_installers.debug.description',
  },
]

async function run(providerId, name, action) {
  const key = `${providerId}:${name}`
  hooksLoading.value[key] = true
  try {
    const result = await api.post(`/hooks/${name}/${action}?provider=${encodeURIComponent(providerId)}`)
    if (!result.ok) {
      flash(result.msg || t('shell.settings_hook_installers.op_failed'), 'error')
      return
    }
    flash(result.msg)
    await props.reload()
  } finally {
    hooksLoading.value[key] = false
  }
}

function toggleHook(provider, name) {
  run(provider.id, name, provider[name]?.installed ? 'uninstall' : 'install')
}

// Install is idempotent and rewrites a command that has drifted from what
// regin writes today, so repairing stale wiring is the same call as a fresh
// install — no separate endpoint, and no remove-then-reinstall round trip.
function refreshHook(providerId, name) {
  run(providerId, name, 'install')
}
</script>

<template>
  <div class="sv-section-header">
    <h2 class="sv-section-title">{{ t('shell.settings_hook_installers.title') }}</h2>
    <i18n-t keypath="shell.settings_hook_installers.desc" tag="p" class="sv-section-desc" scope="global">
      <template #needs_repair><em>{{ t('shell.settings_hook_installers.needs_repair') }}</em></template>
      <template #refresh><strong>{{ t('common.actions.refresh') }}</strong></template>
      <template #repair_cmd><code>regin hooks repair</code></template>
      <template #other_checkout><em>{{ t('shell.settings_hook_installers.other_checkout') }}</em></template>
      <template #adopt><strong>{{ t('shell.settings_hook_installers.adopt') }}</strong></template>
      <template #adopt_cmd><code>regin hooks adopt</code></template>
    </i18n-t>
  </div>

  <div class="space-y-4">
    <Card v-for="provider in providers" :key="provider.id">
      <div class="flex items-start justify-between gap-4 mb-3">
        <div>
          <h3 class="text-sm font-semibold text-gray-800">{{ provider.name }}</h3>
          <div class="text-xs text-gray-500 mt-0.5"><code>{{ provider.hook_settings_path }}</code></div>
        </div>
        <Badge
          :color="provider.hooks_supported ? 'green' : 'gray'"
          :label="provider.hooks_supported ? t('shell.settings_hook_installers.hooks_supported') : t('shell.settings_hook_installers.not_supported')"
        />
      </div>
      <div class="space-y-3">
        <HookCard
          v-for="h in hookDefinitions"
          :key="`${provider.id}:${h.key}`"
          :title="t(h.titleKey)"
          :subtitle="t(h.subtitleKey)"
          :installed="provider[h.key]?.installed ?? null"
          :loading="hooksLoading[`${provider.id}:${h.key}`]"
          :stale="provider[h.key]?.stale ?? false"
          :routed-events="provider[h.key]?.routed_events ?? []"
          :commands="provider[h.key]?.commands ?? {}"
          :expected-commands="provider[h.key]?.expected_commands ?? {}"
          :stale-events="provider[h.key]?.stale_events ?? []"
          :missing-events="provider[h.key]?.missing_events ?? []"
          :foreign-events="provider[h.key]?.foreign_events ?? []"
          :foreign-roots="provider[h.key]?.foreign_roots ?? []"
          @toggle="toggleHook(provider, h.key)"
          @refresh="refreshHook(provider.id, h.key)"
          @adopt="run(provider.id, h.key, 'adopt')"
        >
          <template #description>
            <i18n-t :keypath="h.descriptionKey" scope="global">
              <template #not><strong>{{ t('shell.settings_hook_installers.debug.not') }}</strong></template>
            </i18n-t>
          </template>
        </HookCard>
      </div>
    </Card>
  </div>
</template>

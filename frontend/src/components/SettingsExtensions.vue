<script setup>
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../api.js'
import Badge from './Badge.vue'
import Card from './Card.vue'
import Button from './ui/Button.vue'
import Select from './ui/Select.vue'
import { useExtensions } from '../composables/useExtensions.js'
import { useProjects } from '../composables/useProjects.js'

const { t } = useI18n()
const { items, loading, busy, load, trust, untrust, enable, disable } = useExtensions()
const { items: projects, ensure: ensureProjects } = useProjects()

const isAdmin = computed(() => api.getStoredUser()?.role === 'admin')
const ALL = 'all'
const scope = ref(ALL)
const scopeValue = computed(() => (scope.value === ALL ? null : scope.value))
const scopeOptions = computed(() => [
  { value: ALL, label: t('shell.settings_extensions.scope_all') },
  ...projects.value.map(p => ({ value: p.id, label: p.name })),
])

const STATE_COLOR = { trusted: 'green', discovered: 'amber', invalid: 'red' }

function projectName(id) {
  return projects.value.find(p => p.id === id)?.name || `#${id}`
}

function scopeText(row) {
  const name = row.project_id == null ? t('shell.settings_extensions.scope_all') : projectName(row.project_id)
  return `${name}: ${row.enabled ? t('shell.settings_extensions.on') : t('shell.settings_extensions.off')}`
}

function locationText(ext) {
  return ext.location === 'user' ? t('shell.settings_extensions.location_user')
    : t('shell.settings_extensions.location_repo', { repo: ext.repo })
}

const isBusy = (ext, verb) => busy.value === `${ext.id}:${verb}`

onMounted(() => { load(); ensureProjects() })
</script>

<template>
  <div class="space-y-5">
    <div class="sv-section-header">
      <h2 class="sv-section-title">{{ t('shell.settings_extensions.title') }}</h2>
      <p class="sv-section-desc">{{ t('shell.settings_extensions.desc') }}</p>
    </div>

    <p v-if="!isAdmin" class="empty-state" data-testid="extensions-read-only">
      {{ t('shell.settings_extensions.read_only') }}
    </p>

    <div v-if="isAdmin" class="ext-scope">
      <label class="field-label" for="ext-scope">{{ t('shell.settings_extensions.scope_label') }}</label>
      <Select id="ext-scope" v-model="scope" :options="scopeOptions"
              :aria-label="t('shell.settings_extensions.scope_label')" data-testid="extensions-scope" />
    </div>

    <div v-if="loading" class="empty-state">{{ t('shell.settings_extensions.loading') }}</div>
    <div v-else-if="!items.length" class="empty-state" data-testid="extensions-empty">
      {{ t('shell.settings_extensions.empty') }}
    </div>
    <Card v-else :no-padding="true">
      <div class="overflow-x-auto">
        <table class="tbl" data-testid="extensions-table">
          <thead>
            <tr>
              <th>{{ t('shell.settings_extensions.col.extension') }}</th>
              <th>{{ t('shell.settings_extensions.col.location') }}</th>
              <th>{{ t('shell.settings_extensions.col.trust') }}</th>
              <th>{{ t('shell.settings_extensions.col.fingerprint') }}</th>
              <th>{{ t('shell.settings_extensions.col.enabled') }}</th>
              <th v-if="isAdmin">{{ t('shell.settings_extensions.col.actions') }}</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="ext in items" :key="ext.path" :data-testid="`extension-row-${ext.id}`">
              <td>
                <div class="font-medium">{{ ext.name || ext.id }}</div>
                <div class="text-xs text-slate-500 font-mono">{{ ext.id }}<template v-if="ext.version"> · {{ ext.version }}</template></div>
                <p v-if="ext.error" class="ext-error" role="alert">{{ ext.error }}</p>
              </td>
              <td class="text-xs">{{ locationText(ext) }}</td>
              <td>
                <Badge :color="STATE_COLOR[ext.state]" :label="t(`shell.settings_extensions.state.${ext.state}`)" />
                <div v-if="ext.code_changed" class="text-xs text-slate-500 mt-1">
                  {{ t('shell.settings_extensions.code_changed') }}
                </div>
              </td>
              <td class="text-xs font-mono text-slate-500">{{ ext.fingerprint || '—' }}</td>
              <td class="text-xs">
                <div v-for="row in ext.enabled" :key="String(row.project_id)">{{ scopeText(row) }}</div>
                <span v-if="!ext.enabled.length" class="text-slate-500">{{ t('shell.settings_extensions.off') }}</span>
              </td>
              <td v-if="isAdmin">
                <div v-if="ext.state !== 'invalid'" class="ext-actions">
                  <Button v-if="ext.state === 'discovered'" variant="primary" size="sm"
                          :disabled="isBusy(ext, 'trust')" :data-testid="`trust-${ext.id}`" @click="trust(ext)">
                    {{ t('shell.settings_extensions.trust') }}
                  </Button>
                  <Button v-else-if="ext.location === 'repo'" variant="ghost" size="sm"
                          :disabled="isBusy(ext, 'untrust')" @click="untrust(ext)">
                    {{ t('shell.settings_extensions.untrust') }}
                  </Button>
                  <Button variant="secondary" size="sm" :disabled="isBusy(ext, 'enable')"
                          :data-testid="`enable-${ext.id}`" @click="enable(ext, scopeValue)">
                    {{ t('shell.settings_extensions.enable') }}
                  </Button>
                  <Button variant="ghost" size="sm" :disabled="isBusy(ext, 'disable')"
                          @click="disable(ext, scopeValue)">
                    {{ t('shell.settings_extensions.disable') }}
                  </Button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
    </Card>
  </div>
</template>

<style scoped>
.ext-scope {
    max-width: 20rem;
}
.ext-actions {
    display: flex;
    flex-wrap: wrap;
    gap: 0.375rem;
}
.ext-error {
    margin-top: 0.25rem;
    font-size: 0.75rem;
    color: var(--color-danger);
    overflow-wrap: anywhere;
}
</style>

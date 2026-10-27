<script setup>
import { useI18n } from 'vue-i18n'
import Card from './Card.vue'
import Badge from './Badge.vue'
import Button from './ui/Button.vue'
import Select from './ui/Select.vue'

defineProps({
  isAdmin: { type: Boolean, default: false },
  thresholdsForm: { type: Object, default: null },
  saving: { type: Boolean, default: false },
  preview: { type: Object, default: null },
  stats: { type: Object, default: null },
  resetPolicy: { type: Number, default: 0 },
  resetOptions: { type: Array, default: () => [] },
  resetting: { type: Boolean, default: false },
  resetCount: { type: Number, default: 0 },
  resetLabel: { type: String, default: 'All time' },
})

defineEmits(['update:resetPolicy', 'save-thresholds', 'reset-log'])

const { t, n: fmtNumber } = useI18n()
</script>

<template>
  <div class="sv-section-header">
    <h2 class="sv-section-title">{{ t('shell.settings_rule_triggers.title') }}</h2>
    <i18n-t keypath="shell.settings_rule_triggers.desc" tag="p" class="sv-section-desc" scope="global">
      <template #noisy><strong>{{ t('shell.settings_rule_triggers.word_noisy') }}</strong></template>
      <template #active><strong>{{ t('shell.settings_rule_triggers.word_active') }}</strong></template>
      <template #dead><strong>{{ t('shell.settings_rule_triggers.word_dead') }}</strong></template>
      <template #link><router-link to="/trace/triggers" class="text-blue-700 hover:underline focus-visible:ring-2 focus-visible:ring-blue-500">{{ t('shell.settings_rule_triggers.link_text') }}</router-link></template>
    </i18n-t>
  </div>

  <div class="sv-group">
    <div class="sv-group-label">{{ t('shell.settings_rule_triggers.health_label') }}</div>
    <i18n-t keypath="shell.settings_rule_triggers.health_meta" tag="p" class="sv-group-meta" scope="global">
      <template #noisy><strong>{{ t('shell.settings_rule_triggers.word_noisy') }}</strong></template>
      <template #dead><strong>{{ t('shell.settings_rule_triggers.word_dead_cap') }}</strong></template>
    </i18n-t>
    <Card :no-padding="true">
      <div v-if="!thresholdsForm" class="p-5 text-sm text-gray-500">{{ t('common.status.loading') }}</div>
      <table v-else class="tbl">
        <thead>
          <tr><th>{{ t('shell.settings_rule_triggers.col_setting') }}</th><th class="text-right">{{ t('shell.settings_rule_triggers.col_value') }}</th></tr>
        </thead>
        <tbody>
          <tr>
            <td>
              <div class="font-medium text-gray-900">{{ t('shell.settings_rule_triggers.noisy_rate') }}</div>
              <div class="text-xs text-gray-400 mt-1"><code>noisy_min_rate_pct</code> {{ t('shell.settings_rule_triggers.percent_unit') }}</div>
            </td>
            <td class="text-right">
              <input type="number" min="0" max="100" :aria-label="'noisy_min_rate_pct'"
                v-model.number="thresholdsForm.noisy_min_rate_pct"
                class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-24 text-right focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" />
            </td>
          </tr>
          <tr>
            <td>
              <div class="font-medium text-gray-900">{{ t('shell.settings_rule_triggers.noisy_fires') }}</div>
              <div class="text-xs text-gray-400 mt-1"><code>noisy_min_fires</code></div>
            </td>
            <td class="text-right">
              <input type="number" min="0" :aria-label="'noisy_min_fires'"
                v-model.number="thresholdsForm.noisy_min_fires"
                class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-24 text-right focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" />
            </td>
          </tr>
          <tr>
            <td>
              <div class="font-medium text-gray-900">{{ t('shell.settings_rule_triggers.dead_checks') }}</div>
              <div class="text-xs text-gray-400 mt-1"><code>dead_min_checks</code></div>
            </td>
            <td class="text-right">
              <input type="number" min="1" :aria-label="'dead_min_checks'"
                v-model.number="thresholdsForm.dead_min_checks"
                class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-24 text-right focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500" />
            </td>
          </tr>
          <tr>
            <td>
              <div class="font-medium text-gray-900">{{ t('shell.settings_rule_triggers.default_range') }}</div>
              <div class="text-xs text-gray-400 mt-1"><code>default_range</code></div>
            </td>
            <td class="text-right">
              <Select :aria-label="'default_range'" v-model="thresholdsForm.default_range"
                :options="['24h', '7d', '30d', 'all']" />
            </td>
          </tr>
        </tbody>
      </table>
    </Card>

    <div class="mt-4 flex items-center gap-3">
      <Button variant="primary"
        :disabled="saving || !isAdmin"
        @click="$emit('save-thresholds')">
        {{ saving ? t('common.status.saving') : t('shell.settings_rule_triggers.save') }}
      </Button>
      <span v-if="!isAdmin" class="text-xs text-amber-700">{{ t('shell.settings_rule_triggers.admin_required_thresholds') }}</span>
      <Badge v-if="preview" color="blue">
        {{ t('shell.settings_rule_triggers.preview', { noisy: preview.noisy, dead: preview.dead }) }}
      </Badge>
    </div>
  </div>

  <div class="sv-group mt-6">
    <div class="sv-group-label">{{ t('shell.settings_rule_triggers.retention_label') }}</div>
    <p class="sv-group-meta">{{ t('shell.settings_rule_triggers.retention_meta') }}</p>
    <Card>
      <div v-if="!stats" class="text-sm text-gray-500">{{ t('common.status.loading') }}</div>
      <div v-else class="space-y-3">
        <dl class="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-3 text-sm">
          <div>
            <dt class="text-xs text-gray-500">{{ t('shell.settings_rule_triggers.total_events') }}</dt>
            <dd class="font-mono text-base text-gray-900">{{ fmtNumber(stats.total) }}</dd>
          </div>
          <div>
            <dt class="text-xs text-gray-500">{{ t('shell.settings_rule_triggers.distinct_rules') }}</dt>
            <dd class="font-mono text-base text-gray-900">{{ stats.distinct_rules }}</dd>
          </div>
          <div>
            <dt class="text-xs text-gray-500">{{ t('shell.settings_rule_triggers.oldest_row') }}</dt>
            <dd class="font-mono text-xs text-gray-700">{{ stats.oldest_at || '—' }}</dd>
          </div>
        </dl>
        <div class="flex items-center gap-3 pt-1 flex-wrap">
          <label class="inline-flex items-center gap-2 text-sm">
            <span class="text-xs text-gray-500">{{ t('shell.settings_rule_triggers.policy') }}</span>
            <Select :model-value="resetPolicy"
              @update:model-value="$emit('update:resetPolicy', Number($event))"
              :options="resetOptions"
              :disabled="resetting || !isAdmin" />
          </label>
          <span class="text-xs text-gray-500 font-mono">
            → {{ t('shell.settings_rule_triggers.rows', { count: fmtNumber(resetCount) }, resetCount) }}
          </span>
          <Button variant="danger"
            :disabled="resetting || !isAdmin || resetCount === 0"
            @click="$emit('reset-log')">
            {{ resetting ? t('shell.settings_rule_triggers.resetting') : t('shell.settings_rule_triggers.reset_button', { label: resetLabel }) }}
          </Button>
          <span v-if="!isAdmin" class="text-xs text-amber-700">{{ t('shell.settings_rule_triggers.admin_required') }}</span>
        </div>
      </div>
    </Card>
  </div>
</template>

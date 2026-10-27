<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { translateOr } from '../i18n'
import Card from './Card.vue'
import ToggleSwitch from './ToggleSwitch.vue'
import Button from './ui/Button.vue'
import Select from './ui/Select.vue'
import ListInput from './ListInput.vue'

// Generic editor for one nested settings block (agent_memory, agent_messages,
// …). `fields` carries per-field metadata from /api/settings/<block>; `form`
// is the edited {key: value} copy. Renders one card per `group`, each a
// Setting | Value table — the same table-in-card pattern the Configuration
// and Hook Handlers tabs use.
const props = defineProps({
  // The API block name (`agent-memory`, `tasks`, …): the stable half of each
  // field's translation key, the field's own `key` being the other.
  block: { type: String, default: '' },
  title: { type: String, default: '' },
  description: { type: String, default: '' },
  fields: { type: Array, default: () => [] },
  form: { type: Object, default: null },
  saving: { type: Boolean, default: false },
  warnings: { type: Array, default: () => [] },
})

defineEmits(['save'])

const i18n = useI18n()
const { t } = i18n

// Server-sent chrome: translated by stable key, the server's text otherwise.
const blockKey = computed(() => props.block.replace(/-/g, '_'))
function fieldLabel(f) {
  return translateOr(i18n, `shell.settings_fields.${blockKey.value}.${f.key}`, f.label)
}
function fieldDescription(f) {
  return translateOr(i18n, `shell.settings_field_descriptions.${blockKey.value}.${f.key}`, f.description)
}
function fieldAddLabel(f) {
  if (!f.add_label) return t('shell.settings_block.add_command')
  return translateOr(i18n, `shell.settings_field_add_labels.${blockKey.value}.${f.key}`, f.add_label)
}
function warningText(w) {
  const key = `shell.settings_warnings.${w.code}`
  return i18n.te(key) || i18n.te(key, 'en') ? t(key, w.params || {}) : w.text
}
function groupLabel(name) {
  const slug = String(name).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  return translateOr(i18n, `shell.settings_groups.${slug}`, name)
}

// One card per `group`, preserving first-seen order of the field list.
const groups = computed(() => {
  const out = []
  for (const f of props.fields) {
    let g = out.find(x => x.name === f.group)
    if (!g) { g = { name: f.group, fields: [] }; out.push(g) }
    g.fields.push(f)
  }
  return out
})
</script>

<template>
  <div class="sv-section-header">
    <h2 class="sv-section-title">{{ title }}</h2>
    <p class="sv-section-desc">{{ description }}</p>
  </div>

  <div v-if="!form" class="text-sm text-gray-500">{{ t('common.status.loading') }}</div>
  <template v-else>
    <div
      v-for="w in warnings"
      :key="w.code"
      role="status"
      class="mb-4 rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-sm text-amber-800"
    >
      {{ warningText(w) }}
    </div>

    <div
      v-for="(g, i) in groups"
      :key="g.name"
      class="sv-group"
      :class="{ 'mt-6': i > 0 }"
    >
      <div class="sv-group-label">{{ groupLabel(g.name) }}</div>
      <Card :no-padding="true">
        <table class="tbl">
          <thead>
            <tr><th>{{ t('shell.settings_block.setting') }}</th><th class="text-right">{{ t('shell.settings_block.value') }}</th></tr>
          </thead>
          <tbody>
            <tr v-for="f in g.fields" :key="f.key">
              <td>
                <div class="font-medium text-gray-900">{{ fieldLabel(f) }}</div>
                <div class="text-xs text-gray-500 mt-0.5 leading-snug">{{ fieldDescription(f) }}</div>
                <div class="text-xs text-gray-400 mt-1">
                  <i18n-t keypath="shell.settings_block.key_default" tag="span" scope="global">
                    <template #key><code>{{ f.key }}</code></template>
                    <template #default_value><code>{{ String(f.default) }}</code></template>
                  </i18n-t>
                </div>
              </td>
              <td class="text-right align-top whitespace-nowrap">
                <ToggleSwitch
                  v-if="f.type === 'bool'"
                  v-model="form[f.key]"
                  :aria-label="f.key"
                />
                <Select
                  v-else-if="f.type === 'choice'"
                  v-model="form[f.key]"
                  :aria-label="f.key"
                  :options="f.options"
                />
                <input
                  v-else-if="f.type === 'string'"
                  type="text"
                  v-model="form[f.key]"
                  :aria-label="f.key"
                  class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-56 max-w-full text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                />
                <div
                  v-else-if="f.type === 'list'"
                  class="w-64 max-w-full text-left ml-auto"
                >
                  <ListInput
                    v-model="form[f.key]"
                    :placeholder="f.placeholder || '/command'"
                    :entry-label="t('shell.settings_block.entry_label', { key: f.key })"
                    :add-label="fieldAddLabel(f)"
                  />
                </div>
                <input
                  v-else
                  type="number"
                  :min="f.min"
                  :max="f.max"
                  :step="f.step"
                  v-model.number="form[f.key]"
                  :aria-label="f.key"
                  class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 w-24 text-right focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500"
                />
              </td>
            </tr>
          </tbody>
        </table>
      </Card>
    </div>

    <div class="mt-5">
      <Button
        variant="primary"
        :disabled="saving"
        @click="$emit('save')"
      >
        {{ saving ? t('common.status.saving') : t('shell.settings_block.save') }}
      </Button>
    </div>
  </template>
</template>

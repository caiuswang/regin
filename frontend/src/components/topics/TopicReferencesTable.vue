<script setup>
import { useI18n } from 'vue-i18n'
import { enumLabel } from '../../utils/enumLabel.js'
import Badge from '../Badge.vue'
import Icon from '../ui/Icon.vue'

defineProps({
  refs: { type: Array, default: () => [] },
  title: { type: String, default: '' },
})

const i18n = useI18n()
const { t } = i18n

// Trailing slash = the whole subtree cited as one ref (lib/topics/core.py::is_dir_ref).
function isDirRef(path) {
  return typeof path === 'string' && path.endsWith('/')
}

function roleColor(role) {
  if (role === 'test') return 'green'
  if (role === 'architecture' || role === 'overview') return 'blue'
  if (role === 'api' || role === 'entrypoint') return 'purple'
  return 'gray'
}
</script>

<template>
  <div>
    <h3 class="topics-subsection-title">{{ title || t('guidance.topic_references_table.title') }}</h3>
    <ul class="sm:hidden space-y-2">
      <li v-for="ref in (refs || [])" :key="`m:${ref.role}:${ref.path}`" class="rounded-md border border-border px-2.5 py-2">
        <div class="flex items-center gap-1.5 mb-1">
          <Badge :color="roleColor(ref.role)" :label="ref.role" />
          <Badge :color="(ref.tier || 'primary') === 'primary' ? 'blue' : 'gray'" :label="enumLabel(i18n, 'ref_tier', ref.tier || 'primary')" />
        </div>
        <span class="inline-flex items-center gap-1">
          <Icon v-if="isDirRef(ref.path)" name="folder" :size="12" class="shrink-0 text-gray-500" />
          <code class="text-xs break-all">{{ ref.path }}</code>
        </span>
      </li>
      <li v-if="!(refs || []).length" class="text-sm text-gray-500">{{ t('guidance.topic_references_table.empty') }}</li>
    </ul>
    <div class="overflow-x-auto max-sm:hidden">
      <table class="tbl">
        <thead><tr><th>{{ t('guidance.topic_references_table.col.role') }}</th><th>{{ t('guidance.topic_references_table.col.tier') }}</th><th>{{ t('guidance.topic_references_table.col.path') }}</th></tr></thead>
        <tbody>
          <tr v-for="ref in (refs || [])" :key="`${ref.role}:${ref.path}`">
            <td><Badge :color="roleColor(ref.role)" :label="ref.role" /></td>
            <td><Badge :color="(ref.tier || 'primary') === 'primary' ? 'blue' : 'gray'" :label="enumLabel(i18n, 'ref_tier', ref.tier || 'primary')" /></td>
            <td>
              <span class="inline-flex items-center gap-1">
                <Icon v-if="isDirRef(ref.path)" name="folder" :size="12" class="shrink-0 text-gray-500" />
                <code class="text-xs whitespace-nowrap">{{ ref.path }}</code>
              </span>
            </td>
          </tr>
          <tr v-if="!(refs || []).length">
            <td colspan="3" class="text-gray-500">{{ t('guidance.topic_references_table.empty') }}</td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

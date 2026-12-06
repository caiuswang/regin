<script setup>
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  approval: { type: Object, required: true },
})
const { t } = useI18n()
const scope = computed(() => props.approval.scope)
const label = (name) => t(`misc.codex_approval.${name}`)
const fieldsByKind = {
  command: ['command', 'cwd'],
  network: ['host', 'protocol'],
  fileChange: ['paths', 'grantRoot'],
  permissions: ['cwd'],
}

function entryPath(path) {
  if (path?.type === 'path') return path.path
  if (path?.type === 'glob_pattern') return `${label('glob')} · ${path.pattern}`
  if (path?.type !== 'special' || !path.value?.kind) return ''
  const { kind, subpath } = path.value
  return [label(`special.${kind}`), subpath].filter(Boolean).join(' · ')
}

function permissionFields(requested) {
  const fields = []
  if (typeof requested?.network?.enabled === 'boolean') {
    fields.push(['network', label(requested.network.enabled ? 'enabled' : 'disabled')])
  }
  const fs = requested?.fileSystem
  for (const access of ['read', 'write']) {
    if (Array.isArray(fs?.[access]) && fs[access].length) fields.push([access, fs[access]])
  }
  if (Array.isArray(fs?.entries)) {
    for (const entry of fs.entries) {
      const path = entryPath(entry?.path)
      if (path && ['read', 'write', 'deny'].includes(entry?.access)) {
        fields.push([entry.access, path])
      }
    }
  }
  if (Number.isInteger(fs?.globScanMaxDepth)) fields.push(['globDepth', fs.globScanMaxDepth])
  return fields
}

const fields = computed(() => {
  const data = scope.value
  const fields = (fieldsByKind[data.kind] || []).map(key => [key, data[key]])
  if (data.kind === 'permissions') fields.push(...permissionFields(data.requested))
  return [...fields, ['reason', data.reason]].filter(([, value]) => value != null)
})
function text(value) {
  return Array.isArray(value) ? value.join('\n') : value
}
</script>

<template>
  <div class="approval-scope" data-testid="codex-approval-scope" :data-scope="scope.kind">
    <dl>
      <div v-for="([name, value], at) in fields" :key="at" class="approval-field" :data-field="name">
        <dt>{{ label(name) }}</dt>
        <dd><code>{{ text(value) }}</code></dd>
      </div>
    </dl>
    <p v-if="scope.kind === 'permissions'" class="approval-note">{{ label('turn') }}</p>
    <p v-if="approval.approval_disabled_reason" class="approval-limitation">{{ approval.approval_disabled_reason }}</p>
  </div>
</template>

<style scoped>
.approval-scope {
  min-width: 0;
  container-type: inline-size;
  display: grid;
  gap: 0.75rem;
  color: var(--color-fg);
  font-size: 0.875rem;
  line-height: 1.5;
}

dl {
  display: grid;
  gap: 0.625rem;
}

dl, dt, dd, p {
  margin: 0;
}

.approval-field {
  display: grid;
  gap: 0.25rem;
  min-width: 0;
}

dt {
  color: var(--color-fg-muted);
  font-size: 0.8125rem;
  font-weight: 600;
}

dd {
  min-width: 0;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.approval-field[data-field='command'] dd {
  padding: 0.625rem 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 0.5rem;
  background: var(--color-surface-2);
}

.approval-field:is([data-field='reason'], [data-field='network'], [data-field='globDepth']) code {
  font-family: inherit;
}

.approval-note {
  color: var(--color-fg-muted);
}

.approval-limitation {
  color: var(--color-warning-strong);
  overflow-wrap: anywhere;
}

@container (min-width: 28rem) {
  .approval-field:not([data-field='command']) {
    grid-template-columns: 8.5rem minmax(0, 1fr);
    column-gap: 0.75rem;
    align-items: baseline;
  }
}
</style>

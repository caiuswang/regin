<script setup>
// One slot of the Workbench tab: its contributions as rows to reorder, hide,
// and (feature sections only) open by default.
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'
import Icon from '../ui/Icon.vue'
import { moveRow } from '../../workbench/editor.js'
import { coreKey } from '../../workbench/core.js'
import { extensionTitle } from '../../workbench/runtime.js'

const props = defineProps({
  slotId: { type: String, required: true },
  rows: { type: Array, required: true },
  customized: { type: Boolean, default: false },
  canWrite: { type: Boolean, default: false },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['update'])
const { t } = useI18n()

const withOpen = props.slotId === 'feature.section'
const slug = props.slotId.replace('.', '-')

function label(id) {
  const key = coreKey(id)
  return key ? t(`pipeline.workbench_editor.contrib.${key.replace(/-/g, '_')}`) : extensionTitle(id)
}

function move(index, delta) {
  emit('update', moveRow(props.rows, index, index + delta))
}

function toggle(index, field) {
  emit('update', props.rows.map((r, i) => (i === index ? { ...r, [field]: !r[field] } : r)))
}
</script>

<template>
  <section class="pl-panel wb-slot" data-pl-part="panel" :data-testid="`wb-slot-${slug}`" :aria-labelledby="`wb-slot-${slug}-title`">
    <header class="pl-panel__head" data-pl-part="panel-head">
      <h3 :id="`wb-slot-${slug}-title`" class="pl-panel__title" data-pl-part="panel-title">
        {{ slotId === 'page' ? 'Extension pages' : t(`pipeline.workbench_editor.slot.${slug.replace('-', '_')}`) }}
      </h3>
      <code class="pl-panel__sub wb-slot-id" data-pl-part="panel-meta">{{ slotId }}</code>
      <span
        class="wb-tag" data-pl-part="tag" :data-pl-dashed="customized ? undefined : ''"
        :data-testid="`wb-slot-${slug}-state`"
      >{{ customized ? t('pipeline.workbench_editor.customized') : t('pipeline.workbench_editor.inherited') }}</span>
    </header>
    <ol class="wb-list">
      <li
        v-for="(row, i) in rows" :key="row.id" class="wb-row" data-pl-part="row"
        :class="{ 'is-hidden': row.hidden }" :data-testid="`wb-row-${slug}-${row.id}`"
      >
        <span class="wb-pos" data-pl-part="row-id">{{ i + 1 }}</span>
        <span class="wb-label">{{ label(row.id) }}</span>
        <code class="wb-id">{{ row.id }}</code>
        <Checkbox
          class="wb-check" :model-value="!row.hidden" :disabled="!canWrite || busy"
          :label="t('pipeline.workbench_editor.shown')"
          :data-testid="`wb-shown-${slug}-${row.id}`" @update:model-value="toggle(i, 'hidden')"
        />
        <Checkbox
          v-if="withOpen" class="wb-check" :model-value="row.open" :disabled="!canWrite || busy"
          :label="t('pipeline.workbench_editor.open')"
          :data-testid="`wb-open-${slug}-${row.id}`" @update:model-value="toggle(i, 'open')"
        />
        <span v-if="canWrite" class="wb-actions">
          <Button
            variant="ghost" size="sm" data-pl-part="key" :disabled="i === 0 || busy"
            :aria-label="t('pipeline.workbench_editor.move_up', { label: label(row.id) })"
            :data-testid="`wb-up-${slug}-${row.id}`" @click="move(i, -1)"
          ><Icon name="arrow-up" :size="12" /></Button>
          <Button
            variant="ghost" size="sm" data-pl-part="key" :disabled="i === rows.length - 1 || busy"
            :aria-label="t('pipeline.workbench_editor.move_down', { label: label(row.id) })"
            :data-testid="`wb-down-${slug}-${row.id}`" @click="move(i, 1)"
          ><Icon name="arrow-down" :size="12" /></Button>
        </span>
      </li>
    </ol>
  </section>
</template>

<style scoped>
.wb-slot-id { font-size: 11px; }
.wb-tag {
    margin-left: auto; font-size: 11px; padding: 0 0.45rem; border: 1px solid var(--color-border);
    border-radius: var(--radius-sm); color: var(--color-fg-muted);
}
.wb-tag[data-pl-dashed] { border-style: dashed; }
.wb-list { margin: 0; padding: 0; list-style: none; }
.wb-row {
    display: grid; grid-template-columns: 1.4rem minmax(6rem, 12rem) minmax(0, 1fr) auto auto auto;
    align-items: center; gap: 0.5rem; min-height: 40px; padding: 0.25rem 1.1rem 0.25rem 0.6rem;
    border-top: 1px solid var(--color-border-subtle); font-size: 12.5px;
}
.wb-row.is-hidden .wb-label, .wb-row.is-hidden .wb-id { opacity: 0.5; text-decoration: line-through; }
.wb-pos { font-size: 11px; font-variant-numeric: tabular-nums; text-align: right; color: var(--color-fg-subtle); }
.wb-label { min-width: 0; overflow-wrap: anywhere; }
.wb-id { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-size: 11px; color: var(--color-fg-subtle); }
.wb-check { font-size: 12px; color: var(--color-fg-muted); white-space: nowrap; }
.wb-actions { display: inline-flex; gap: 0.15rem; }
@media (max-width: 640px) {
    .wb-row { grid-template-columns: 1.4rem minmax(0, 1fr) auto; row-gap: 0.15rem; }
    .wb-id { display: none; }
}
@media (min-width: 1201px) and (max-width: 1600px) {
    .wb-row { grid-template-columns: 1.4rem minmax(0, 1fr) auto; row-gap: 0.15rem; }
    .wb-id { display: none; }
}
</style>

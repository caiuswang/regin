<script setup>
// One pane of the archive dialog: blocker rows, each linking to the object
// that blocks, optionally with a checkbox (the settle pane).
import { useI18n } from 'vue-i18n'
import Checkbox from '../ui/Checkbox.vue'

defineProps({
  items: { type: Array, required: true },
  linkFor: { type: Function, required: true },
  checkable: { type: Boolean, default: false },
  testid: { type: String, required: true },
})
const checked = defineModel('checked', { type: Object, default: () => ({}) })
const { t } = useI18n()

const keyOf = b => `${b.kind}:${b.id}`
function toggle(b, on) {
  checked.value = { ...checked.value, [keyOf(b)]: on }
}
</script>

<template>
  <ul class="ail" :data-testid="testid">
    <li v-for="b in items" :key="keyOf(b)" class="ail-row" :data-testid="`archive-blocker-${b.kind}-${b.id}`">
      <Checkbox
        v-if="checkable"
        :model-value="checked[keyOf(b)] !== false"
        :data-testid="`archive-settle-${b.kind}-${b.id}`"
        @update:model-value="on => toggle(b, on)"
      />
      <span class="ail-kind">{{ t(`pipeline.feature_archive.kind.${b.kind}`) }}</span>
      <router-link v-if="linkFor(b)" :to="linkFor(b)" class="ail-id focus-visible:outline-2 focus-visible:outline-blue-500">{{ b.id }}</router-link>
      <span v-else class="ail-id">{{ b.id }}</span>
      <span class="ail-reason">{{ b.reason }}</span>
    </li>
  </ul>
</template>

<style scoped>
.ail { display: flex; flex-direction: column; gap: 0.3rem; font-size: 0.8125rem; }
.ail-row { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: baseline; }
.ail-kind { font-weight: 600; }
.ail-id { font-family: var(--font-mono); overflow-wrap: anywhere; }
a.ail-id { color: inherit; text-decoration: underline; }
.ail-reason { color: var(--color-fg-muted); flex-basis: 100%; }
</style>

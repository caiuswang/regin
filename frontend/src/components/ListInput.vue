<script setup>
import { computed, defineModel } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from './ui/Button.vue'

// Defaults preserve the original path-list usage in the Configuration tab;
// callers (e.g. SettingsBlock) override them for other list[str] fields.
const props = defineProps({
  placeholder: { type: String, default: '' },
  entryLabel: { type: String, default: '' },
  addLabel: { type: String, default: '' },
})
const { t } = useI18n()
const placeholderText = computed(() => props.placeholder || t('misc.list_input.placeholder'))
const entryText = computed(() => props.entryLabel || t('misc.list_input.entry'))
const addText = computed(() => props.addLabel || t('misc.list_input.add'))

const items = defineModel({ type: Array, default: () => [] })

function add() {
  items.value = [...items.value, '']
}

function remove(index) {
  items.value = items.value.filter((_, i) => i !== index)
}

function update(index, value) {
  const copy = [...items.value]
  copy[index] = value
  items.value = copy
}
</script>

<template>
  <div>
    <div class="flex flex-col gap-1.5 mb-1.5">
      <div v-for="(item, pos) in items" :key="pos" class="flex items-center gap-1.5">
        <input
          type="text"
          :value="item"
          @input="update(pos, $event.target.value)"
          :aria-label="entryText"
          class="text-sm border border-gray-300 rounded-md px-2.5 py-1.5 flex-1 focus:outline-none focus-visible:ring-2 focus-visible:ring-blue-500 bg-white"
          :placeholder="placeholderText"
        >
        <Button variant="ghost" size="icon" :aria-label="t('misc.list_input.remove', { label: entryText })" @click="remove(pos)">&times;</Button>
      </div>
    </div>
    <Button variant="link" size="sm" @click="add">{{ addText }}</Button>
  </div>
</template>

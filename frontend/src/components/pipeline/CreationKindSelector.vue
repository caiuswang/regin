<script setup>
import { CREATE_KINDS } from '../../composables/usePipelineCreate.js'
import Button from '../ui/Button.vue'
defineProps({ kind: String, disabled: Boolean })
defineEmits(['select'])
</script>

<template>
  <div class="creation-kinds" data-testid="creation-kind-selector">
    <Button v-for="entry in CREATE_KINDS" :key="entry.kind"
            :variant="kind === entry.kind ? 'secondary' : 'ghost'" size="sm"
            data-pl-part="key" :data-testid="'creation-kind-' + entry.kind"
            :aria-pressed="kind === entry.kind" :disabled="disabled"
            @click="$emit('select', entry.kind)">{{ entry.label }}</Button>
  </div>
</template>

<style scoped>
.creation-kinds { display: flex; flex-wrap: wrap; gap: 0.35rem; margin-bottom: 0.75rem; }
</style>

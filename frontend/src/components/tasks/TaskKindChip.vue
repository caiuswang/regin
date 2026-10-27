<script setup>
// A free-form task is the default and carries no chip: marking every row
// "task" would be noise on the one kind that says nothing about its deliverable.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import Badge from '../Badge.vue'

const props = defineProps({
  kind: { type: String, default: '' },
})

const COLOR = { spec: 'blue', build: 'green', fix: 'amber' }
const color = computed(() => COLOR[props.kind] || '')
const { t } = useI18n()
</script>

<template>
  <Badge v-if="color" :color="color" :label="t(`pipeline.task_kind_chip.${kind}`)" data-pl-part="tag" data-testid="task-kind-chip" />
</template>

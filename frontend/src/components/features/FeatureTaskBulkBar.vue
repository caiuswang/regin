<script setup>
// The workbench task section's selection bar. Launch counts only the selected
// rows the server would arm, and is not drawn when none would (I1).
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'

defineProps({
  count: { type: Number, required: true },
  armable: { type: Number, default: 0 },
  busy: { type: Boolean, default: false },
})
const emit = defineEmits(['arm', 'move', 'clear'])
const { t } = useI18n()
</script>

<template>
  <div class="ftb" role="region" :aria-label="t('misc.feature_task_verbs.bulk_aria')" data-testid="feature-task-bulk">
    <span class="ftb-count">{{ t('misc.feature_task_verbs.selected', { n: count }) }}</span>
    <Button
      v-if="armable" variant="secondary" size="sm" :disabled="busy"
      data-testid="feature-task-bulk-arm" @click="emit('arm')"
    >{{ t('misc.feature_task_verbs.bulk_arm', { n: armable }) }}</Button>
    <Button
      variant="secondary" size="sm" :disabled="busy"
      data-testid="feature-task-bulk-move" @click="emit('move')"
    >{{ t('misc.feature_task_verbs.bulk_move') }}</Button>
    <Button
      variant="ghost" size="sm" data-testid="feature-task-bulk-clear"
      :aria-label="t('misc.feature_task_verbs.clear_aria')" @click="emit('clear')"
    >
      <Icon name="x" :size="12" />
      <span>{{ t('common.actions.clear') }}</span>
    </Button>
  </div>
</template>

<style scoped>
.ftb {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem;
    margin-bottom: 0.5rem; padding: 0.4rem 0.6rem;
    border: 1px solid var(--color-primary); border-radius: var(--radius-lg);
    background: var(--color-info-soft);
}
.ftb-count {
    font-size: 0.8125rem; font-weight: 600; color: var(--color-fg);
    font-variant-numeric: tabular-nums; margin-right: 0.25rem;
}
</style>

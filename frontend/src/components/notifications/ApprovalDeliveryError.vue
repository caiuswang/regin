<script setup>
import { useI18n } from 'vue-i18n'
import { useNotificationCenter } from '../../composables/useNotificationCenter'
import Button from '../ui/Button.vue'

const { t } = useI18n()
const { approvalDeliveryError } = useNotificationCenter()
</script>

<template>
  <div v-if="approvalDeliveryError" class="approval-error">
    <span role="alert">{{ t('misc.codex_approval.not_delivered', approvalDeliveryError) }}</span>
    <Button variant="ghost" size="sm" @click="approvalDeliveryError = null">
      {{ t('common.actions.dismiss') }}
    </Button>
  </div>
</template>

<style scoped>
.approval-error {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 0.5rem;
  padding: 0.5rem 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 0.5rem;
  background: var(--color-surface);
  color: var(--color-danger);
  font-size: 0.85rem;
  overflow-wrap: anywhere;
  pointer-events: auto;
}
</style>

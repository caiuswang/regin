<script setup>
// The archived state of the page, and the one write it leaves open.
//
// Every other write on an archived feature is refused server-side, so the
// controller withdraws those controls; this is where the operator learns why
// and takes the feature back into the working set.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import { asOf } from '../../utils/ledgerFormat'

const props = defineProps({
  featureId: { type: Number, required: true },
  archivedAt: { type: String, required: true },
  canWrite: { type: Boolean, default: false },
})
const emit = defineEmits(['unarchived'])
const { t } = useI18n()

const busy = ref(false)
const failed = ref('')
const when = computed(() => asOf(props.archivedAt) || props.archivedAt)

async function unarchive() {
  busy.value = true
  failed.value = ''
  try {
    const res = await api.post(`/features/${props.featureId}/unarchive`)
    if (res?.ok === false) {
      failed.value = t('pipeline.feature_archive.unarchive_failed', { error: res.msg })
      return
    }
    emit('unarchived', res)
  } catch (e) {
    failed.value = t('pipeline.feature_archive.unarchive_failed', { error: e?.message || e })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="fab" role="status" data-testid="feature-archived-banner">
    <Icon name="archive" :size="14" />
    <span class="fab-text">{{ t('pipeline.feature_archive.banner', { time: when }) }}</span>
    <Button
      v-if="canWrite"
      variant="secondary" size="sm"
      data-testid="feature-unarchive"
      :disabled="busy"
      @click="unarchive"
    >{{ busy ? t('pipeline.feature_archive.unarchiving') : t('pipeline.feature_archive.unarchive') }}</Button>
    <p v-if="failed" class="fab-fail" role="alert" data-testid="feature-unarchive-failed">{{ failed }}</p>
  </section>
</template>

<style scoped>
.fab {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem 0.75rem;
    margin-top: 0.75rem; border-radius: 0.5rem; padding: 0.5rem 0.75rem;
    background: var(--color-surface-hover);
    border: 1px solid var(--color-border); color: var(--color-fg); font-size: 0.8125rem;
}
.fab-text { flex: 1 1 16rem; min-width: 0; }
.fab-fail {
    flex: 1 1 100%; border-radius: 0.5rem; background: var(--color-red-50);
    color: var(--color-red-700); padding: 0.4rem 0.6rem;
}
</style>

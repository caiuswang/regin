<script setup>
// The archive dialog's second step: move the archived feature's bulk out of
// the database into a package on disk. The estimate is the pack's own dry
// run; the pack itself re-plans, so a figure that drifted meanwhile is only
// an estimate, never a promise.
import { computed, onMounted, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import { fmtBytes } from '../../utils/traceFormatters'

const props = defineProps({
  featureId: { type: Number, required: true },
})
const emit = defineEmits(['packed', 'close'])
const { t } = useI18n()

const estimate = ref(null)
const packed = ref(null)
const busy = ref(false)
const failed = ref('')

const body = (extra = {}) => ({ kind: 'feature', subject: props.featureId, ...extra })
const rows = computed(() => Object.values(estimate.value?.tables || {}).reduce((a, n) => a + n, 0))
const bytes = computed(() => {
  const n = estimate.value?.estimated_bytes
  return n == null ? t('pipeline.feature_archive.cold.unknown_bytes') : (fmtBytes(n) || '0 B')
})

const unsent = e => t('pipeline.feature_archive.cold.unsent', { error: e?.message || e })

onMounted(async () => {
  try {
    const res = await api.post('/archive/packages', body({ dry_run: true }))
    if (res?.ok === false) failed.value = res.msg || t('pipeline.feature_archive.cold.refused')
    else estimate.value = res
  } catch (e) {
    failed.value = unsent(e)
  }
})

async function pack() {
  busy.value = true
  failed.value = ''
  try {
    const res = await api.post('/archive/packages', body())
    if (res?.ok === false) {
      failed.value = res.msg || t('pipeline.feature_archive.cold.refused')
      return
    }
    packed.value = res
    emit('packed', res)
  } catch (e) {
    failed.value = unsent(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <section class="cas" data-testid="cold-archive-step">
    <p class="cas-done" role="status">{{ t('pipeline.feature_archive.cold.archived') }}</p>
    <template v-if="packed">
      <p class="cas-line" data-testid="cold-archive-packed">
        {{ t('pipeline.feature_archive.cold.packed', { id: packed.package_id, sessions: packed.sessions.length }) }}
      </p>
      <code class="cas-path" data-testid="cold-archive-path">{{ packed.path }}</code>
    </template>
    <template v-else>
      <p class="cas-line">{{ t('pipeline.feature_archive.cold.explain') }}</p>
      <p v-if="estimate" class="cas-line" data-testid="cold-archive-estimate">
        {{ t('pipeline.feature_archive.cold.estimate', {
          bytes, rows, sessions: estimate.sessions.length, shared: estimate.shared_sessions.length,
        }) }}
      </p>
      <p v-else-if="!failed" class="cas-line">{{ t('pipeline.feature_archive.cold.estimating') }}</p>
    </template>
    <p v-if="failed" class="cas-fail" role="alert" data-testid="cold-archive-failed">{{ failed }}</p>
    <div class="cas-actions">
      <Button variant="secondary" size="sm" data-testid="cold-archive-close" @click="emit('close')">
        {{ packed ? t('pipeline.feature_archive.cold.close') : t('pipeline.feature_archive.cold.skip') }}
      </Button>
      <Button
        v-if="!packed"
        variant="primary"
        size="sm"
        data-testid="cold-archive-confirm"
        :disabled="!estimate || busy"
        @click="pack"
      >{{ busy ? t('pipeline.feature_archive.cold.packing') : t('pipeline.feature_archive.cold.confirm') }}</Button>
    </div>
  </section>
</template>

<style scoped>
.cas { display: flex; flex-direction: column; gap: 0.5rem; font-size: 0.8125rem; }
.cas-done { font-weight: 600; color: var(--color-fg); }
.cas-line { color: var(--color-fg-muted); }
.cas-path {
    font-family: var(--font-mono); font-size: 0.75rem; overflow-wrap: anywhere;
    background: var(--color-surface-2); border-radius: var(--radius-md); padding: 0.3rem 0.5rem;
}
.cas-fail {
    border-radius: 0.5rem; background: var(--color-red-50);
    color: var(--color-red-700); padding: 0.4rem 0.6rem;
}
.cas-actions { display: flex; justify-content: flex-end; gap: 0.5rem; margin-top: 0.25rem; }
</style>

<script setup>
import { computed, ref, watch, onUnmounted } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Checkbox from '../ui/Checkbox.vue'

const props = defineProps({ traceId: { type: String, required: true }, revision: { type: Array, default: () => [] } })
const { t, locale } = useI18n()
const usage = ref(null)
const error = ref('')
const busy = ref(false)
const selected = ref(false)
let request = 0
let disposed = false
let refreshPending = false
const limitLabel = computed(() => {
  const labels = { five_hour: t('sessions.quota.five_hour'), weekly: t('sessions.quota.weekly'), monthly: t('sessions.quota.monthly'), other: t('sessions.quota.other') }
  return labels[usage.value?.limit_kind] || labels.other
})
const enabled = computed(() => usage.value?.retry_consent === 'enabled')
watch(enabled, value => { selected.value = value })
const attempting = computed(() => usage.value?.retry_state === 'attempting')
const resetLabel = computed(() => {
  if (!usage.value?.reset_at) return ''
  const date = new Date(usage.value.reset_at)
  if (!Number.isFinite(date.getTime())) return ''
  return date.toLocaleString(locale.value, { timeZone: usage.value.reset_timezone || undefined })
})

async function refresh() {
  if (disposed) return
  if (busy.value) {
    refreshPending = true
    return
  }
  refreshPending = false
  const version = ++request
  const traceId = props.traceId
  try {
    const result = await api.get(`/sessions/${encodeURIComponent(traceId)}/quota`)
    if (version === request && traceId === props.traceId) {
      usage.value = result
      error.value = ''
    }
  } catch (e) {
    if (version === request && usage.value?.state === 'limited') error.value = t('sessions.quota.refresh_failed')
  }
}

async function setEnabled(checked) {
  if (busy.value) return
  selected.value = checked
  busy.value = true
  error.value = ''
  const traceId = props.traceId
  ++request
  try {
    const result = await api.put(`/sessions/${encodeURIComponent(traceId)}/quota`, { enabled: checked })
    if (traceId !== props.traceId) return
    if (result.ok === false) error.value = result.msg || t('sessions.quota.save_failed')
    else usage.value = result
  } catch (e) {
    if (traceId === props.traceId) error.value = e.message || t('sessions.quota.save_failed')
  } finally {
    selected.value = enabled.value
    busy.value = false
    if (refreshPending || traceId !== props.traceId) refresh()
  }
}

watch(() => props.traceId, () => {
  usage.value = null
  error.value = ''
  refresh()
}, { immediate: true })
watch(() => props.revision, refresh)
onUnmounted(() => { disposed = true; ++request })
</script>

<template>
  <section v-if="usage?.state === 'limited'" class="quota-status" data-testid="session-quota-status" :aria-label="t('sessions.quota.label')">
    <div v-if="usage?.state === 'limited'" role="status">
      <strong>{{ t('sessions.quota.limited', { provider: usage.provider, kind: limitLabel }) }}</strong>
      <p v-if="resetLabel">{{ t('sessions.quota.reset_time', { time: resetLabel, timezone: usage.reset_timezone || '' }) }}</p>
      <p v-else>{{ t('sessions.quota.manual_only') }}</p>
      <p v-if="attempting">{{ t('sessions.quota.attempting') }}</p>
      <Checkbox v-else-if="resetLabel" class="quota-consent" :model-value="selected" :disabled="busy" :label="t('sessions.quota.consent')" @update:model-value="setEnabled" />
      <p v-if="enabled && !attempting">{{ t('sessions.quota.scheduled') }}</p>
      <p v-if="usage.retry_error" role="alert">{{ usage.retry_error }}</p>
    </div>
    <div v-if="error" role="alert" class="quota-error">
      <span>{{ error }}</span>
      <Button size="sm" variant="ghost" @click="refresh">{{ t('sessions.quota.reload') }}</Button>
    </div>
  </section>
</template>

<style scoped>
.quota-status { flex-shrink: 0; margin: 0.75rem 0; padding: 0.5rem 0.75rem; border-left: 2px solid var(--color-amber-400); color: var(--color-slate-800); font-size: 0.8125rem; overflow-wrap: anywhere; }
.quota-status p { margin-top: 0.25rem; }
.quota-consent { display: flex; align-items: center; gap: 0.5rem; margin-top: 0.75rem; min-height: 2.75rem; cursor: pointer; }
.quota-error { display: flex; flex-wrap: wrap; align-items: center; gap: 0.5rem; }
</style>

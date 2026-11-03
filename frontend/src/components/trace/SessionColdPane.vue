<script setup>
// A cold-archived session: its detail lives in a package on disk, so the
// trace cannot be read until the package is restored. The server answers the
// detail routes 409 with `{cold}`; this is what the page shows instead of a
// load failure.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'

const props = defineProps({
  pkg: { type: Object, required: true },
  canRestore: { type: Boolean, default: true },
})
const emit = defineEmits(['restored'])
const { t } = useI18n()

const busy = ref(false)
const failed = ref('')
const fullPath = computed(() => (props.pkg.dir ? `${String(props.pkg.dir).replace(/\/$/, '')}/${props.pkg.path}` : props.pkg.path))

async function restore() {
  busy.value = true
  failed.value = ''
  try {
    const res = await api.post(`/archive/packages/${props.pkg.package_id}/restore`)
    if (res?.ok === false) failed.value = res.msg || t('sessions.session_trace_view.cold.refused')
    else emit('restored', res)
  } catch (e) {
    failed.value = e?.message || String(e)
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <div class="empty-state scp" data-testid="trace-cold">
    <p class="scp-head">{{ t('sessions.session_trace_view.cold.title', { id: pkg.package_id }) }}</p>
    <p class="scp-meta">{{ t('sessions.session_trace_view.cold.created', { at: pkg.created_at }) }}</p>
    <code class="scp-path" data-testid="trace-cold-path">{{ fullPath }}</code>
    <p v-if="failed" class="alert alert-error" role="alert" data-testid="trace-cold-failed">{{ failed }}</p>
    <Button
      v-if="canRestore"
      variant="primary"
      data-testid="trace-cold-restore"
      :disabled="busy"
      @click="restore"
    >{{ busy ? t('sessions.session_trace_view.cold.restoring') : t('sessions.session_trace_view.cold.restore') }}</Button>
  </div>
</template>

<style scoped>
.scp { display: flex; flex-direction: column; align-items: center; gap: 0.5rem; }
.scp-head { font-weight: 600; color: var(--color-fg); }
.scp-meta { font-size: 12px; color: var(--color-fg-muted); }
.scp-path {
    font-family: var(--font-mono); font-size: 12px; overflow-wrap: anywhere; max-width: 100%;
    background: var(--color-surface-2); border-radius: var(--radius-md); padding: 0.3rem 0.5rem;
}
</style>

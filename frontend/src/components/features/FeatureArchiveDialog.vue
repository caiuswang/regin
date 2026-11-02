<script setup>
// The archive confirm: what archiving would hide, and every reason it would
// be refused, read from the same rules the archive re-runs under its lock.
//
// The preview is not a ticket — the write re-checks, so a blocker that
// appears between the read and the click comes back as a 409 carrying a
// fresh preview, and the list below is replaced by it.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  featureId: { type: Number, required: true },
  title: { type: String, default: '' },
  canOpenTrace: { type: Boolean, default: false },
})
const emit = defineEmits(['archived'])
const { t } = useI18n()

const preview = ref(null)
const loading = ref(false)
const busy = ref(false)
const failed = ref('')
const blockers = computed(() => preview.value?.blockers || [])
const ready = computed(() => Boolean(preview.value) && !blockers.value.length)

watch(open, async (isOpen) => {
  if (!isOpen) return
  preview.value = null
  failed.value = ''
  loading.value = true
  const want = props.featureId
  try {
    const body = await api.get(`/features/${want}/archive-preview`)
    if (want === props.featureId) preview.value = body
  } catch (e) {
    failed.value = t('pipeline.feature_archive.preview_failed', { error: e?.message || e })
  } finally {
    loading.value = false
  }
})

const TASK_KINDS = new Set(['task', 'schedule', 'dependency'])
function blockerLink(b) {
  if (b.kind === 'feature') return `/features/${b.id}`
  if (b.kind === 'defect') return `/defects/${b.id}`
  if (TASK_KINDS.has(b.kind)) return `/tasks/${b.id}`
  if (b.kind === 'run' && b.task_id != null) return `/tasks/${b.task_id}`
  if (b.kind === 'session' && props.canOpenTrace) return `/trace/sessions/${encodeURIComponent(b.id)}`
  return null
}

async function submit() {
  if (!ready.value || busy.value) return
  busy.value = true
  failed.value = ''
  try {
    const res = await api.post(`/features/${props.featureId}/archive`)
    if (res?.ok === false) {
      if (res.body?.preview) preview.value = res.body.preview
      failed.value = res.msg || t('pipeline.feature_archive.refused')
      return
    }
    open.value = false
    emit('archived', res)
  } catch (e) {
    failed.value = t('pipeline.feature_archive.unsent', { error: e?.message || e })
  } finally {
    busy.value = false
  }
}
</script>

<template>
  <Dialog
    v-model:open="open"
    :title="t('pipeline.feature_archive.dialog_title', { title })"
    :description="t('pipeline.feature_archive.dialog_body')"
    data-pl-part="dialog"
    data-testid="feature-archive-dialog"
  >
    <p v-if="loading" class="fa-note" role="status">{{ t('pipeline.feature_archive.loading') }}</p>
    <template v-else-if="preview">
      <p class="fa-counts" data-testid="feature-archive-counts">
        {{ t('pipeline.feature_archive.counts', {
          tasks: preview.tasks, defects: preview.defects,
          exclusive: preview.exclusive_sessions, shared: preview.shared_sessions,
        }) }}
      </p>
      <div v-if="blockers.length" class="fa-blocked" data-testid="feature-archive-blockers">
        <p class="fa-blocked__head">{{ t('pipeline.feature_archive.blocked_heading') }}</p>
        <ul>
          <li v-for="b in blockers" :key="`${b.kind}:${b.id}`" :data-testid="`archive-blocker-${b.kind}-${b.id}`">
            <span class="fa-kind">{{ t(`pipeline.feature_archive.kind.${b.kind}`) }}</span>
            <router-link v-if="blockerLink(b)" :to="blockerLink(b)" class="fa-id focus-visible:outline-2 focus-visible:outline-blue-500">{{ b.id }}</router-link>
            <span v-else class="fa-id">{{ b.id }}</span>
            <span class="fa-reason">{{ b.reason }}</span>
          </li>
        </ul>
      </div>
      <p v-else class="fa-note" data-testid="feature-archive-ready">{{ t('pipeline.feature_archive.ready') }}</p>
    </template>
    <p v-if="failed" class="fa-fail" role="alert" data-testid="feature-archive-failed">{{ failed }}</p>

    <template #footer>
      <Button variant="secondary" size="sm" @click="open = false">{{ t('pipeline.feature_archive.cancel') }}</Button>
      <Button
        variant="primary" size="sm"
        data-testid="feature-archive-confirm"
        :disabled="!ready || busy"
        @click="submit"
      >{{ busy ? t('pipeline.feature_archive.archiving') : t('pipeline.feature_archive.confirm') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.fa-counts { font-size: 0.8125rem; color: var(--color-fg); }
.fa-note { font-size: 0.8125rem; color: var(--color-fg-muted); margin-top: 0.5rem; }
.fa-blocked {
    margin-top: 0.75rem; border-radius: 0.5rem; padding: 0.5rem 0.65rem;
    background: var(--color-amber-50); color: var(--color-amber-800); font-size: 0.8125rem;
}
.fa-blocked__head { font-weight: 600; margin-bottom: 0.35rem; }
.fa-blocked ul { display: flex; flex-direction: column; gap: 0.25rem; }
.fa-blocked li { display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: baseline; }
.fa-kind { font-weight: 600; }
.fa-id { font-family: var(--font-mono); overflow-wrap: anywhere; }
a.fa-id { color: inherit; text-decoration: underline; }
.fa-reason { color: var(--color-fg-muted); }
.fa-fail {
    margin-top: 0.75rem; border-radius: 0.5rem; background: var(--color-red-50);
    color: var(--color-red-700); padding: 0.4rem 0.6rem; font-size: 0.8125rem;
}
</style>

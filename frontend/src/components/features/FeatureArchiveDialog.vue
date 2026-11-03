<script setup>
// The archive confirm, in three panes read from the same rules the archive
// re-runs under its lock: what must be abandoned first, what the archive
// settles itself (`cascade`), and what only the operator can clear. Once the
// archive lands, a second step offers to move the bulk to disk.
//
// The preview is not a ticket — the write re-checks, so a blocker that
// appears between the read and the click comes back as a 409 carrying a
// fresh preview, and the panes are replaced by it.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import ArchiveItemList from './ArchiveItemList.vue'
import ColdArchiveStep from './ColdArchiveStep.vue'
import { foldRunsIntoTasks } from '../../utils/featureArchive'

const open = defineModel('open', { type: Boolean, default: false })
const props = defineProps({
  featureId: { type: Number, required: true },
  title: { type: String, default: '' },
  canOpenTrace: { type: Boolean, default: false },
})
const emit = defineEmits(['archived', 'packed'])
const { t } = useI18n()

const preview = ref(null)
const loading = ref(false)
const busy = ref(false)
const failed = ref('')
const step = ref('review')
const checked = ref({})

const manual = computed(() => foldRunsIntoTasks(preview.value?.blockers || []))
const settle = computed(() => preview.value?.cascadable || [])
const abandonFirst = computed(() => preview.value?.stage_blocker || null)
// Unchecking an item cannot narrow the cascade — the server settles all of
// them or none — so it means "I will handle this by hand" and holds submit.
const allSettled = computed(() => settle.value.every(b => checked.value[`${b.kind}:${b.id}`] !== false))
const ready = computed(() => Boolean(preview.value) && !manual.value.length && allSettled.value)

async function loadPreview({ keepFailure = false } = {}) {
  loading.value = true
  if (!keepFailure) failed.value = ''
  const want = props.featureId
  try {
    const body = await api.get(`/features/${want}/archive-preview`)
    if (want === props.featureId) preview.value = body
  } catch (e) {
    failed.value = t('pipeline.feature_archive.preview_failed', { error: e?.message || e })
  } finally {
    loading.value = false
  }
}

watch(open, (isOpen) => {
  if (!isOpen) return
  preview.value = null
  checked.value = {}
  step.value = 'review'
  loadPreview()
}, { immediate: true })

const TASK_KINDS = new Set(['task', 'schedule', 'dependency'])
function blockerLink(b) {
  if (b.kind === 'feature') return `/features/${b.id}`
  if (b.kind === 'defect') return `/defects/${b.id}`
  if (TASK_KINDS.has(b.kind)) return `/tasks/${b.id}`
  if (b.kind === 'run' && b.task_id != null) return `/tasks/${b.task_id}`
  if (b.kind === 'session' && props.canOpenTrace) return `/trace/sessions/${encodeURIComponent(b.id)}`
  return null
}

async function write(path, body) {
  const res = await api.post(`/features/${props.featureId}${path}`, body)
  if (res?.ok !== false) return res
  if (res.body?.preview) preview.value = res.body.preview
  failed.value = res.msg || t('pipeline.feature_archive.refused')
  return null
}

// Abandon and archive are two writes behind one confirm; when the archive
// is then refused the feature stays abandoned, so the preview is re-read
// (keeping the refusal on screen) rather than offering to abandon it again.
async function submit() {
  if (!ready.value || busy.value) return
  busy.value = true
  failed.value = ''
  let abandoned = false
  try {
    if (abandonFirst.value) {
      if (!(await write('/abandon'))) return
      abandoned = true
    }
    const res = await write('/archive', { cascade: settle.value.length > 0 })
    if (res) {
      step.value = 'cold'
      emit('archived', res)
      return
    }
  } catch (e) {
    failed.value = t('pipeline.feature_archive.unsent', { error: e?.message || e })
  } finally {
    busy.value = false
  }
  if (abandoned) await loadPreview({ keepFailure: true })
}
</script>

<template>
  <Dialog
    v-model:open="open"
    :title="t('pipeline.feature_archive.dialog_title', { title })"
    :description="t('pipeline.feature_archive.dialog_body')"
    wide
    data-pl-part="dialog"
    data-testid="feature-archive-dialog"
  >
    <ColdArchiveStep
      v-if="step === 'cold'"
      :feature-id="featureId"
      @packed="r => emit('packed', r)"
      @close="open = false"
    />
    <template v-else>
      <p v-if="loading && !preview" class="fa-note" role="status">{{ t('pipeline.feature_archive.loading') }}</p>
      <template v-else-if="preview">
        <p class="fa-counts" data-testid="feature-archive-counts">
          {{ t('pipeline.feature_archive.counts', {
            tasks: preview.tasks, defects: preview.defects,
            exclusive: preview.exclusive_sessions, shared: preview.shared_sessions,
          }) }}
        </p>
        <div class="fa-panes">
          <section class="fa-pane" :class="{ 'is-on': abandonFirst }" data-testid="archive-pane-abandon">
            <h3 class="fa-pane__head">{{ t('pipeline.feature_archive.pane.abandon') }}</h3>
            <p v-if="abandonFirst" class="fa-pane__text">{{ abandonFirst.reason }} — {{ t('pipeline.feature_archive.pane.abandon_hint') }}</p>
            <p v-else class="fa-pane__none">{{ t('pipeline.feature_archive.pane.abandon_none') }}</p>
          </section>
          <section class="fa-pane" :class="{ 'is-on': settle.length }" data-testid="archive-pane-settle">
            <h3 class="fa-pane__head">{{ t('pipeline.feature_archive.pane.settle') }}</h3>
            <ArchiveItemList v-if="settle.length" v-model:checked="checked" :items="settle" :link-for="blockerLink" checkable testid="archive-settle-list" />
            <p v-else class="fa-pane__none">{{ t('pipeline.feature_archive.pane.none') }}</p>
            <p v-if="!allSettled" class="fa-pane__text">{{ t('pipeline.feature_archive.pane.unchecked') }}</p>
          </section>
          <section class="fa-pane fa-pane--warn" :class="{ 'is-on': manual.length }" data-testid="archive-pane-manual">
            <h3 class="fa-pane__head">{{ t('pipeline.feature_archive.pane.manual') }}</h3>
            <ArchiveItemList v-if="manual.length" :items="manual" :link-for="blockerLink" testid="archive-manual-list" />
            <p v-else class="fa-pane__none">{{ t('pipeline.feature_archive.pane.none') }}</p>
          </section>
        </div>
      </template>
      <p v-if="failed" class="fa-fail" role="alert" data-testid="feature-archive-failed">{{ failed }}</p>
    </template>

    <template v-if="step === 'review'" #footer>
      <Button variant="ghost" size="sm" data-testid="feature-archive-recheck" :disabled="loading" @click="loadPreview">
        {{ t('pipeline.feature_archive.recheck') }}
      </Button>
      <Button variant="secondary" size="sm" @click="open = false">{{ t('pipeline.feature_archive.cancel') }}</Button>
      <Button
        variant="primary" size="sm"
        data-testid="feature-archive-confirm"
        :disabled="!ready || busy"
        @click="submit"
      >{{ busy ? t('pipeline.feature_archive.archiving')
        : abandonFirst ? t('pipeline.feature_archive.abandon_confirm') : t('pipeline.feature_archive.confirm') }}</Button>
    </template>
  </Dialog>
</template>

<style scoped>
.fa-counts { font-size: 0.8125rem; color: var(--color-fg); }
.fa-note { font-size: 0.8125rem; color: var(--color-fg-muted); margin-top: 0.5rem; }
.fa-panes {
    display: grid; gap: 0.75rem; margin-top: 0.75rem;
    grid-template-columns: repeat(auto-fit, minmax(12rem, 1fr));
}
.fa-pane {
    min-width: 0; border: 1px solid var(--color-border-subtle); border-radius: 0.5rem;
    padding: 0.55rem 0.7rem; font-size: 0.8125rem; color: var(--color-fg-muted);
}
.fa-pane.is-on { border-color: var(--color-border); color: var(--color-fg); background: var(--color-surface-2); }
.fa-pane--warn.is-on { background: var(--color-amber-50); color: var(--color-amber-800); border-color: var(--color-amber-300); }
.fa-pane__head { font-size: 0.75rem; font-weight: 600; text-transform: uppercase; letter-spacing: 0.04em; margin-bottom: 0.4rem; }
.fa-pane__text { margin-top: 0.35rem; }
.fa-pane__none { color: var(--color-fg-faint); }
.fa-fail {
    margin-top: 0.75rem; border-radius: 0.5rem; background: var(--color-red-50);
    color: var(--color-red-700); padding: 0.4rem 0.6rem; font-size: 0.8125rem;
}
</style>

<script setup>
// The viewer toolbar (R3). It changes nothing itself: a view, layout or
// anchor change is emitted for the mount to write (the /files URL, or the
// drawer's store), and a different file is a `navigate`, like a relative link.
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import { useCopy } from '../../composables/useCopy'
import {
  TEXT_BACKED, downloadFile, isLoopbackHost, lineAnchor, readFileText, vscodeHref,
} from './actions'
import { filesPageHref } from './source'

const props = defineProps({
  meta: { type: Object, required: true },
  source: { type: Object, required: true },
  view: { type: String, required: true },
  layout: { type: String, default: '' },
  hasRendered: { type: Boolean, default: false },
  lines: { type: Object, default: null },
})
const emit = defineEmits(['view', 'layout', 'anchor', 'navigate'])

const { t } = useI18n()
const { copyText, isCopied } = useCopy()
const error = ref('')

const isPathSource = computed(() => !!props.source.path)
const atHead = computed(() => props.source.rev === 'HEAD')
const atWorktree = computed(() => !props.source.rev || props.source.rev === 'WORKTREE')
const showRevSwitch = computed(() => isPathSource.value && (props.meta.in_head || atHead.value))
const copyPath = computed(() => (props.source.project ? props.source.path : props.meta.abs_path) || '')
const canOnDisk = computed(() => !!props.source.span && !!props.meta.abs_path)
const vscode = computed(() => (!props.source.preview && props.meta.abs_path && isLoopbackHost()
  ? vscodeHref(props.meta.abs_path, props.lines?.start)
  : ''))

function setRev(rev) {
  if (rev === 'HEAD' ? atHead.value : atWorktree.value) return
  const next = { ...props.source }
  if (rev === 'HEAD') next.rev = 'HEAD'
  else delete next.rev
  emit('navigate', next, '')
}

function toggleDiff() {
  if (props.view !== 'diff') emit('view', 'diff')
  else emit('view', props.hasRendered ? 'source' : '')
}

function openOnDisk() {
  emit('navigate', { session: props.source.session, path: props.meta.abs_path }, '')
}

async function run(action) {
  error.value = ''
  try {
    await action()
  } catch (err) {
    error.value = err.message || t('misc.file_actions.action_failed')
  }
}

const copyContent = () => run(async () => copyText(await readFileText(props.source), 'content'))
const download = () => run(() => downloadFile(props.source, props.meta.name))

// The link names the page, not the drawer, so it opens the same view in any
// tab; on /files it also becomes the current URL's anchor.
function copyLink() {
  const anchor = lineAnchor(props.lines)
  const href = filesPageHref(props.source, { view: props.view, layout: props.layout }, anchor)
  emit('anchor', anchor)
  copyText(`${window.location.origin}${href}`, 'link')
}

const pressed = (on) => (on ? 'true' : 'false')
const variant = (on) => (on ? 'primary' : 'secondary')
const copyLabel = (what) => (isCopied(what) ? t('common.status.copied') : t(`misc.file_actions.copy_${what}`))
</script>

<template>
  <div class="fa" role="toolbar" :aria-label="t('misc.file_actions.toolbar_aria')" data-testid="file-actions">
    <div v-if="showRevSwitch" class="fa-group" role="group" :aria-label="t('misc.file_actions.rev_aria')">
      <Button size="sm" :variant="variant(atWorktree)" :aria-pressed="pressed(atWorktree)"
              data-testid="file-rev-worktree" @click="setRev('WORKTREE')">{{ t('misc.file_actions.worktree') }}</Button>
      <Button size="sm" :variant="variant(atHead)" :aria-pressed="pressed(atHead)"
              data-testid="file-rev-head" @click="setRev('HEAD')">{{ 'HEAD' }}</Button>
    </div>
    <div v-if="hasRendered && view !== 'diff'" class="fa-group" role="group" :aria-label="t('misc.file_actions.view_mode_aria')">
      <Button size="sm" :variant="variant(view !== 'source')" :aria-pressed="pressed(view !== 'source')"
              data-testid="file-view-rendered" @click="emit('view', '')">{{ t('misc.file_actions.rendered') }}</Button>
      <Button size="sm" :variant="variant(view === 'source')" :aria-pressed="pressed(view === 'source')"
              data-testid="file-view-source" @click="emit('view', 'source')">{{ t('misc.file_actions.source') }}</Button>
    </div>
    <Button v-if="meta.diffable" size="sm" :variant="variant(view === 'diff')"
            :aria-pressed="pressed(view === 'diff')" data-testid="file-action-diff"
            @click="toggleDiff">{{ t('misc.file_actions.changes_vs_head') }}</Button>
    <div v-if="view === 'diff'" class="fa-group" role="group" :aria-label="t('misc.file_actions.diff_layout_aria')">
      <Button size="sm" :variant="variant(layout !== 'inline')" :aria-pressed="pressed(layout !== 'inline')"
              data-testid="file-diff-side" @click="emit('layout', '')">{{ t('misc.file_actions.side_by_side') }}</Button>
      <Button size="sm" :variant="variant(layout === 'inline')" :aria-pressed="pressed(layout === 'inline')"
              data-testid="file-diff-inline" @click="emit('layout', 'inline')">{{ t('misc.file_actions.inline') }}</Button>
    </div>
    <Button v-if="canOnDisk" size="sm" data-testid="file-action-on-disk" @click="openOnDisk">
      {{ t('misc.file_actions.on_disk') }}
    </Button>
    <span class="fa-sep" aria-hidden="true" />
    <Button v-if="copyPath" size="sm" variant="ghost" data-testid="file-action-copy-path"
            @click="copyText(copyPath, 'path')">{{ copyLabel('path') }}</Button>
    <Button v-if="TEXT_BACKED.has(meta.preview)" size="sm" variant="ghost" data-testid="file-action-copy-content"
            @click="copyContent">{{ copyLabel('content') }}</Button>
    <Button v-if="!source.preview" size="sm" variant="ghost" data-testid="file-action-copy-link"
            @click="copyLink">{{ copyLabel('link') }}</Button>
    <Button v-if="!source.preview" size="sm" variant="ghost" data-testid="file-action-download" @click="download">{{ t('common.actions.download') }}</Button>
    <Button v-if="vscode" as="a" :href="vscode" size="sm" variant="ghost"
            data-testid="file-action-vscode">{{ t('misc.file_actions.open_vscode') }}</Button>
    <p v-if="error" class="fa-error" role="alert">{{ error }}</p>
  </div>
</template>

<style scoped>
.fa {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.35rem;
  min-width: 0;
}
.fa-group { display: flex; gap: 0.25rem; }
.fa-sep { flex: 1; }
.fa-error { flex-basis: 100%; font-size: 12px; color: var(--color-danger); }
</style>

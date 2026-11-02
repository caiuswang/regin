<script setup>
// Capture an idea without leaving the page you are on.
//
// The /tasks composer is a destination: reaching it costs a navigation, and a
// navigation mid-thought is the thing that loses the idea. This is the same
// capture bound to a bubble and a chord, mounted once by the app shell, so it
// is reachable from every route and returns you to exactly where you were.
//
// It is deliberately narrower than the /tasks composer — title, details,
// images, and the issue field. Tags are curation, and curation is what /tasks
// is for; the issue field is the opposite of curation, since pasting a
// reference is what lets an idea be captured without typing anything at all.
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Dialog from '../ui/Dialog.vue'
import Input from '../ui/Input.vue'
import NavIcon from '../NavIcon.vue'
import TaskImageStrip from './TaskImageStrip.vue'
import RefTextarea from '../refs/RefTextarea.vue'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { TITLE_MAX } from '../../composables/useTasks.js'
import { useFlash } from '../../composables/useFlash.js'
import { useQuickCapture } from '../../composables/useQuickCapture.js'
import { useProjects } from '../../composables/useProjects.js'
import { shellProjectId, useShellScope } from '../../composables/usePipelineScope.js'
import { useAttachments } from '../../composables/useAttachments.js'
import { caretTarget, withCaretInsert } from '../../utils/caret'
import { attachmentRefBlock } from '../../utils/attachmentRefs'

defineProps({
  // The phone blocker bar is `position: fixed` at the bottom of the viewport;
  // the bubble has to step over it rather than sit under it.
  inset: { type: Boolean, default: false },
  // True only for `meta.fixedViewport === true` — today just /live, whose
  // composer runs the full width of a phone exactly where this bubble sits,
  // covering its meta row and swallowing taps meant for it on a view that
  // cannot be scrolled to reveal what is underneath. There is no free corner
  // at that width, so the bubble stands down and the drawer's "New idea"
  // entry carries capture instead. A `'lg'` route (/inbox, the trace view)
  // scrolls normally on a phone and is NOT crowded.
  crowded: { type: Boolean, default: false },
})

const { t } = useI18n()
const { flash } = useFlash()
const { open, draft, error, create, captured } = useQuickCapture()
const {
  items: images, busy: imagesBusy, error: imagesError,
  add: addImages, remove: removeImage, flush: flushImages, reset: resetImages,
} = useAttachments()

const titleInput = ref(null)

// Named on the form, because a capture filed under a project the operator did
// not pick here would otherwise be a side effect they cannot see.
const shellScope = useShellScope()
const { items: projects } = useProjects()
const scopedTo = computed(() => {
  if (!shellScope.value) return ''
  const id = shellProjectId()
  if (id == null) return ''
  return projects.value.find(p => p.id === id)?.name || t('pipeline.quick_capture_bubble.project_fallback', { id })
})

// Spans the POST *and* the image flush, and is the single condition behind
// both the Save button and the Enter key — a keyboard path guarded less
// tightly than the button it mirrors is how a held Enter captures the same
// idea twice.
const submitting = ref(false)

// The text survives a close (that is what makes Escape safe), but the images
// cannot: they are held as browser blobs against a task id that does not exist
// yet, and a thumbnail still sitting there on the next open would belong to an
// idea that was never captured.
watch(open, (isOpen) => { if (!isOpen) resetImages() })

function focusTitle() {
  titleInput.value?.focus()
}

const bodyArea = ref(null)

// Attaching is only half of it: the bytes are useless to a reader until the
// prose names them, and `![](image:N)` is unguessable. The index a held file
// carries is allocated in the browser and asked for at flush, so the reference
// is writable at the moment of the paste rather than after the row exists.
async function takeImages(source, event) {
  const refs = attachmentRefBlock(await addImages(source))
  if (!refs) return
  draft.value.body = withCaretInsert(
    caretTarget(event, bodyArea.value), draft.value.body, refs)
}

async function onPaste(e) {
  if (!attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  await takeImages(e.clipboardData, e)
}

async function onDrop(e) {
  if (!attachmentFilesFrom(e.dataTransfer).length) return
  e.preventDefault()
  await takeImages(e.dataTransfer, e)
}

async function submit() {
  if (submitting.value) return
  submitting.value = true
  try {
    const task = await create()
    if (!task) return
    await flushImages(task.id)
    resetImages()
    captured(task)
    flash(t('pipeline.quick_capture_bubble.captured_flash', { id: task.id }), 'success',
      { link: { to: `/tasks/${task.id}`, label: t('common.actions.open') } })
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <Button
    variant="primary"
    size="icon"
    class="quick-capture-fab h-12 w-12 rounded-full"
    :class="{ 'is-inset': inset, 'is-crowded': crowded }"
    :aria-label="t('pipeline.quick_capture_bubble.capture')"
    :title="t('pipeline.quick_capture_bubble.fab_title')"
    data-testid="quick-capture-fab"
    @click="open = true"
  >
    <NavIcon name="idea" :size="20" />
  </Button>

  <Dialog
    v-model:open="open"
    :title="t('pipeline.quick_capture_bubble.capture')"
    :description="t('pipeline.quick_capture_bubble.description')"
    @open-auto-focus="focusTitle"
  >
    <form
      class="quick-capture-form"
      data-testid="quick-capture-form"
      @submit.prevent="submit"
      @paste="onPaste"
      @dragover.prevent
      @drop="onDrop"
    >
      <div>
        <label class="field-label" for="quick-capture-title">{{ t('pipeline.task_composer_dialog.title_label') }}</label>
        <Input
          id="quick-capture-title"
          ref="titleInput"
          v-model="draft.title"
          type="text"
          :error="!!error"
          :placeholder="t('pipeline.task_composer_dialog.title_placeholder', { max: TITLE_MAX })"
          :aria-label="t('pipeline.quick_capture_bubble.title_aria')"
          @keyup.enter="submit"
        />
      </div>
      <div>
        <label class="field-label" for="quick-capture-body">
          {{ t('pipeline.task_composer_dialog.details') }} <span class="font-normal text-slate-400">{{ t('pipeline.task_composer_dialog.optional') }}</span>
        </label>
        <RefTextarea
          id="quick-capture-body"
          ref="bodyArea"
          v-model="draft.body"
          :project="shellProjectId()"
          :rows="3"
          :aria-label="t('pipeline.quick_capture_bubble.body_aria')"
          @keydown.enter.meta.prevent="submit"
          @keydown.enter.ctrl.prevent="submit"
        />
      </div>
      <div>
        <span class="field-label">{{ t('pipeline.task_composer_dialog.images') }} <span class="font-normal text-slate-400">{{ t('pipeline.quick_capture_bubble.paste_or_drop') }}</span></span>
        <TaskImageStrip
          :items="images"
          :busy="imagesBusy"
          :error="imagesError"
          @pick="takeImages"
          @remove="removeImage"
        />
      </div>
      <p v-if="scopedTo" class="quick-capture-scope" data-testid="quick-capture-scope">
        {{ t('pipeline.quick_capture_bubble.scope', { name: scopedTo }) }}
      </p>
    </form>

    <p v-if="error" class="quick-capture-error" role="alert" data-testid="quick-capture-error">
      {{ error }}
    </p>

    <template #footer>
      <span class="quick-capture-hint">{{ t('pipeline.quick_capture_bubble.hint') }}</span>
      <Button variant="ghost" @click="open = false">{{ t('common.actions.cancel') }}</Button>
      <Button
        variant="primary"
        :disabled="submitting || !draft.title.trim()"
        data-testid="quick-capture-save"
        @click="submit"
      >
        {{ submitting ? t('pipeline.quick_capture_bubble.capturing') : t('pipeline.task_composer_dialog.capture') }}
      </Button>
    </template>
  </Dialog>
</template>

<style scoped>
.quick-capture-scope { font-size: 12px; color: var(--color-fg-muted); }
/* Sizing and colour come from the Button primitive; only the placement and
   the lift are this component's business. */
.quick-capture-fab {
    position: fixed;
    /* `--corner-fab-inset` is the shared reservation (style.css); `--trace-rail-h`
       and `--trace-dock-h` are bands the trace session rail and the follow-up
       composer publish from their own measured heights. The rail is full-bleed
       at every width, so that clearance is not a phone concern — unoffset, this
       bubble sat on top of the rail at 1440 exactly as it did at 375. Measured
       tokens, never guessed constants, are what keep the corner's occupants
       from re-colliding when one of them grows a row. */
    right: var(--corner-fab-inset);
    bottom: calc(var(--corner-fab-inset) + max(var(--trace-rail-h, 0px), var(--trace-dock-h, 0px), var(--blocker-bar-h, 0px)));
    /* Over the page, under every dialog — including its own. */
    z-index: var(--z-dropdown);
    box-shadow: var(--ds-shadow-lg);
    transition: transform 0.15s ease, box-shadow 0.15s ease;
}

.quick-capture-fab:hover { transform: translateY(-1px); }

@media (max-width: 767px) {
  .quick-capture-fab {
      bottom: calc(
        var(--corner-fab-inset)
        + max(var(--trace-rail-h, 0px), var(--trace-dock-h, 0px), var(--blocker-bar-h, 0px))
        + env(safe-area-inset-bottom)
      );
  }
  /* The phone blocker bar is 3.875rem tall (AppLayout uses the same figure
     for the scroller's bottom inset); the extra 1rem is this bubble's own
     gap above it. */
  .quick-capture-fab.is-inset {
      bottom: calc(4.875rem + env(safe-area-inset-bottom));
  }
  /* Breakpoint, not `v-if`: the suppression is purely about there being no
     free corner at this width. */
  .quick-capture-fab.is-crowded { display: none; }
}

@media (prefers-reduced-motion: reduce) {
  .quick-capture-fab { transition: none; }
  .quick-capture-fab:hover { transform: none; }
}

.quick-capture-form {
    display: flex;
    flex-direction: column;
    gap: 0.75rem;
    min-width: 0;
}

.quick-capture-error {
    margin-top: 0.75rem;
    font-size: 0.8125rem;
    color: var(--color-danger);
}
</style>

<style>
/* The footer is portalled with the dialog, so the hint cannot be reached by a
   scoped rule; it is pushed left of the buttons the footer right-aligns. */
.quick-capture-hint {
    margin-right: auto;
    align-self: center;
    font-size: 0.6875rem;
    color: var(--color-fg-subtle);
}
</style>

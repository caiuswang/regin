<script setup>
// The spec the feature was declared with, read back and corrected in place.
//
// `features.body` was write-only from the browser: the declare dialog
// collected it, the create endpoint stored it, and no read ever served it
// again. A spec nobody can read is a spec nobody can check a build against,
// which is the one job the acceptance list has.
//
// Edited on its rendering, with source one click away (`editor/MarkdownEditor`
// says how): an untouched block goes back as the exact bytes it was given. A
// save appends no event — rounds count builds, and
// a reworded sentence is not one.
//
// Images work the way they do in a task's body, and for the same reason: a
// paste attaches the bytes AND writes the `![](image:N)` reference at the
// caret. The syntax is otherwise unguessable, and an attachment the prose
// cannot name is a picture beside the spec rather than a picture in it.
//
// Save and Cancel ride in the editor's sticky head, so they stay in reach
// halfway down a long spec; Cancel, or leaving the page, asks before throwing
// an edited draft away.
//
// A paste uploads at once, so the bytes exist before the spec that cites them
// does. An edit therefore owns what it pasted: Cancel or leaving the page
// detaches it, and a save detaches every picture the edit pasted or opened
// citing that the saved text no longer names. An image only the Images card
// ever attached is never cited, so no edit of the prose can take it away.
//
// A tracked feature's spec lives in its issue, and Refresh overwrites
// `features.body` with the issue's text — so an edit here would be lost on the
// next refresh. The card is read-only there and points at the tracker instead;
// the stage line's Refresh is what pulls the issue's text back in.
//
// A long spec carries its own outline, in the editor and, past a handful of
// headings, beside Edit in the read view — or, where the page has a sticky
// strip for it (`outlineTarget`), in that strip. A `foldable` read view shows
// a long spec's opening and a Keep-reading line; an outline jump into the
// folded part unfolds it first.
import { computed, nextTick, onUnmounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Card from '../Card.vue'
import Icon from '../ui/Icon.vue'
import MarkdownContent from '../MarkdownContent.vue'
import MarkdownEditor from '../editor/MarkdownEditor.vue'
import Outline from '../editor/Outline.vue'
import { OUTLINE_MIN } from '../../editor/outline.js'
import { useDiscardGuard } from '../../composables/useDiscardGuard'
import { attachmentFilesFrom } from '../../utils/attachmentFiles'
import { SPEC_ANCHOR } from '../../utils/featureLinks'
import { imageRefHint, attachmentRefsIn, resolveAttachmentRefs } from '../../utils/attachmentRefs'
import { wordCount } from './specParts.js'

const props = defineProps({
  featureId: { type: Number, required: true },
  body: { type: String, default: null },
  appendText: { type: String, default: '' },
  // The ledger view's list, shared with the Images card — never a second one.
  images: { type: Array, default: () => [] },
  canWrite: { type: Boolean, default: false },
  // Resolves `{ taken, error }`: the `idx` of every image it attached — what
  // the references written back into the text are made of — and why any
  // other image in the same paste was refused.
  attach: { type: Function, default: null },
  // Removes the attachment at an `idx` from the shared list and the server.
  detach: { type: Function, default: null },
  tracked: { type: Boolean, default: false },
  tracker: { type: String, default: '' },
  externalUrl: { type: String, default: null },
  // The feature's project: what an `@` in the spec searches first.
  project: { type: Number, default: null },
  // The feature's title, shown over the editor in its focus layout.
  title: { type: String, default: '' },
  foldable: { type: Boolean, default: false },
  // A selector the read view's outline is teleported into.
  outlineTarget: { type: String, default: null },
  // A selector the read view's Outline / Edit row is teleported into, so a
  // page with a heading row of its own draws no second row above the text.
  actionsTarget: { type: String, default: null },
})
const emit = defineEmits(['saved', 'editing'])
const { t } = useI18n()

const trackerLabel = computed(() => {
  const name = props.tracker || t('misc.feature_spec.the_tracker')
  return name.charAt(0).toUpperCase() + name.slice(1)
})

const editing = ref(false)
const draft = ref('')
watch(editing, value => emit('editing', value))
const saving = ref(false)
const error = ref('')
const area = ref(null)

// The read view's headings, as `MarkdownContent` last rendered them.
const bodyView = ref(null)
const readHeadings = ref([])
const headingIn = (entry) => bodyView.value?.$el?.querySelector(`#${entry.id}`) ?? null
// Only a pick unfolds: `headingIn` is also the outline's scroll-spy lookup,
// run on mount, which would otherwise unfold every spec on arrival. The
// outline scrolls before the unfold renders, while the fold still caps the
// page's height, so a folded pick re-lands once the full body is laid out.
async function unfoldTo(entry) {
  if (!folded.value) return
  unfolded.value = true
  await nextTick()
  headingIn(entry)?.scrollIntoView({ block: 'start' })
}

// Past this many words the overview shows the spec's opening only.
const FOLD_WORDS = 250
const words = computed(() => wordCount(props.body))
const unfolded = ref(false)
const folded = computed(() => props.foldable && !unfolded.value && words.value > FOLD_WORDS)
watch(() => props.featureId, () => { unfolded.value = false })

const rendered = computed(() => resolveAttachmentRefs(props.body, props.images))

// The `idx` the open edit attached through the spec, and those the text cited
// when it was opened — together, every picture a save may have orphaned.
let pasted = new Set()
let cited = new Set()

async function attachHere(source) {
  const result = await props.attach(source)
  for (const item of result?.taken || []) pasted.add(item.idx)
  return result
}

async function detachAll(idxs) {
  for (const idx of idxs) await props.detach?.(idx)
}

// Leaving takes the page's image list with it, so the bytes go straight to the
// server under the id the edit was opened on.
function abandon(featureId) {
  if (!editing.value) return
  for (const idx of pasted) api.del(`/features/${featureId}/attachments/${idx}`)
  pasted = new Set()
  editing.value = false
}
onUnmounted(() => abandon(props.featureId))
watch(() => props.featureId, (_, before) => abandon(before))

function start() {
  if (!props.canWrite || props.tracked) return
  draft.value = [props.body || '', props.appendText].filter(Boolean).join('\n\n')
  pasted = new Set()
  cited = attachmentRefsIn(draft.value)
  error.value = ''
  editing.value = true
}

const { confirmDiscard } = useDiscardGuard(() => editing.value && draft.value !== (props.body || ''))

async function cancel() {
  if (!(await confirmDiscard())) return
  editing.value = false
  error.value = ''
  const dropped = pasted
  pasted = new Set()
  await detachAll(dropped)
}

async function save() {
  if (!props.canWrite || props.tracked || saving.value) return
  saving.value = true
  // The server's own sentence, not a reworded one: `set_body` names the limit
  // it refused on, and the spec is the only field in flight here.
  const res = await api.patch(`/features/${props.featureId}`, { body: draft.value })
  saving.value = false
  if (res?.ok === false) {
    error.value = res.msg || t('misc.feature_spec.save_failed')
    return
  }
  editing.value = false
  const kept = attachmentRefsIn(draft.value)
  const orphaned = [...new Set([...pasted, ...cited])].filter(idx => !kept.has(idx))
  pasted = new Set()
  await detachAll(orphaned)
  // The parent re-seats the whole ledger from the response, so what the page
  // shows after a save is what the server stored — never the local draft.
  emit('saved', res)
}

// Only an image that arrived gets a reference — no placeholder for a picture
// that never did — and any that failed say why under the field the paste
// landed in, even when others in the same paste went through.
async function takeImages(source, event) {
  error.value = ''
  let result
  try {
    result = await attachHere(source)
  } catch (e) {
    error.value = e?.message || t('misc.feature_spec.attach_failed')
    return
  }
  const taken = result?.taken || []
  area.value?.insertImages(taken, event)
  if (result?.error || !taken.length) error.value = result?.error || t('misc.feature_spec.attach_failed')
}

async function onPaste(e) {
  if (!props.attach || !attachmentFilesFrom(e.clipboardData).length) return
  e.preventDefault()
  await takeImages(e.clipboardData, e)
}

// Drop is paste's neighbour and reaches the files a screenshot tool wrote to
// disk rather than to the clipboard. It has no caret of its own, so the
// reference lands at wherever the textarea was last left.
async function onDrop(e) {
  if (!props.attach || !attachmentFilesFrom(e.dataTransfer).length) return
  e.preventDefault()
  await takeImages(e.dataTransfer, e)
}
</script>

<template>
  <Card :id="SPEC_ANCHOR" class="fs-card" data-testid="feature-spec">
    <div :class="['fs-head', { 'is-moved': actionsTarget }]">
      <Teleport :to="actionsTarget || 'body'" :disabled="!actionsTarget" defer>
        <div class="fs-actions">
          <Teleport :to="outlineTarget || 'body'" :disabled="!outlineTarget" defer>
            <Outline
              v-if="body && !editing && readHeadings.length >= OUTLINE_MIN" variant="dropdown"
              :entries="readHeadings" :element-for="headingIn"
              @pick="unfoldTo"
            />
          </Teleport>
          <div v-if="tracked" class="fs-actions" data-testid="feature-spec-tracked">
            <a
              v-if="externalUrl"
              class="fs-tracker-link focus-visible:outline-2 focus-visible:outline-blue-500"
              :href="externalUrl" target="_blank" rel="noopener"
              data-testid="feature-spec-tracker-link"
            >{{ t('misc.feature_spec.edit_in', { tracker: trackerLabel }) }}</a>
            <span v-else class="fs-sub">{{ t('misc.feature_spec.read_only', { tracker: trackerLabel }) }}</span>
          </div>
          <Button
            v-else-if="!editing && canWrite"
            variant="ghost" size="sm" data-testid="feature-spec-edit" @click="start"
          >
            <Icon name="pencil" :size="13" />
            <span>{{ appendText ? 'Review selected requirements' : t('common.actions.edit') }}</span>
          </Button>
        </div>
      </Teleport>
    </div>

    <template v-if="editing && !tracked">
      <MarkdownEditor
        ref="area"
        v-model="draft" :project="project" :feature="featureId" :images="images" :attach="attach && attachHere"
        preview-testid="feature-spec-rich" :title="title" outline
        class="fs-editor"
        :rows="14" spellcheck="false"
        :aria-label="t('misc.feature_spec.input_aria')" data-testid="feature-spec-input"
        @paste="onPaste"
        @dragover.prevent
        @drop="onDrop"
        @submit="save"
        @attach-error="error = $event"
      >
        <template #actions>
          <Button
            variant="primary" size="sm" :disabled="saving || !canWrite || tracked"
            data-testid="feature-spec-save" @click="save"
          >{{ saving ? t('common.status.saving') : t('common.actions.save') }}</Button>
          <Button
            variant="secondary" size="sm" :disabled="saving"
            data-testid="feature-spec-cancel" @click="cancel"
          >{{ t('common.actions.cancel') }}</Button>
        </template>
      </MarkdownEditor>
      <p class="fs-hint">
        {{ t('misc.feature_spec.hint', { hint: imageRefHint() }) }}
      </p>
      <p v-if="error" class="fs-error" role="alert" data-testid="feature-spec-error">
        {{ error }}
      </p>
    </template>

    <template v-else>
      <p v-if="tracked" class="fs-hint" data-testid="feature-spec-tracked-hint">
        {{ t('misc.feature_spec.tracked_hint', { tracker: trackerLabel }) }}
      </p>
      <template v-if="body">
        <MarkdownContent
          ref="bodyView" :class="['fs-body', { 'is-folded': folded }]" :markdown="rendered" refs :project="project"
          data-testid="feature-spec-body" @outline="readHeadings = $event"
        />
        <Button
          v-if="folded" variant="ghost" size="sm" class="fs-more"
          data-testid="feature-spec-more" @click="unfolded = true"
        >{{ t('misc.feature_spec.keep_reading', { n: words }) }}</Button>
      </template>
      <p v-else class="fs-empty" data-testid="feature-spec-empty">
        {{ t('misc.feature_spec.empty') }}
      </p>
    </template>
  </Card>
</template>

<style scoped>
.fs-card { display: flow-root; }
/* Floated so the actions share the first line of the spec instead of
   costing it a row of empty space above the title. */
/* Positioned so the float paints above the folded body: that body's mask
   makes it a stacking context, which otherwise covers the float wherever its
   first heading meets it and swallows the Edit click. */
.fs-head { float: right; margin-left: 0.75rem; position: relative; z-index: 1; }
.fs-head.is-moved { display: none; }
.fs-head + .fs-body,
.fs-head + .fs-empty { margin-top: 0; }
.fs-sub { font-size: 11.5px; color: var(--color-fg-subtle); }
.fs-actions { display: flex; align-items: center; gap: 0.375rem; }
.fs-tracker-link { font-size: 12px; color: var(--color-primary); text-decoration: none; }
.fs-tracker-link:hover { text-decoration: underline; }
.fs-editor { --me-head-bleed: 1.25rem; }
.fs-hint { margin-top: 0.375rem; font-size: 0.6875rem; color: var(--color-fg-faint); }
.fs-error {
    margin-top: 0.375rem; font-size: 0.8125rem; color: var(--color-danger);
    overflow-wrap: anywhere;
}
.fs-body {
    margin-top: 0.75rem; font-size: 0.8125rem; color: var(--color-fg-muted);
    overflow-wrap: anywhere;
}
/* A jump from the outline lands the heading under the page's stuck section
   index, as the ledger's own section jumps do. */
.fs-body :deep(:is(h1, h2, h3, h4)) { scroll-margin-top: 3.25rem; }
.fs-body > :deep(:first-child) { margin-top: 0; }
.fs-body.is-folded {
    max-height: 22rem; overflow: clip;
    mask-image: linear-gradient(to bottom, #000 70%, transparent);
}
.fs-more { margin-top: 0.25rem; }
.fs-body :deep(img) {
    max-width: 100%; height: auto; border-radius: var(--radius-md);
}
.fs-empty {
    margin-top: 0.75rem; font-size: 11.5px; color: var(--color-fg-muted);
}
</style>

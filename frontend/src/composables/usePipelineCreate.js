import { ref } from 'vue'
import { formatter } from '../i18n/active.js'

// Module-level, because the writer and the reader are different components:
// a tab's button or `c` chord asks, and the shell — which owns the three
// dialogs, so every tab can create every kind — answers.
const creating = ref(null)
// What the page that asked already knows about the row to create — a defect
// page names its feature. Cleared by every ask that states none.
const prefill = ref(null)
const opening = ref(0)
// The shell's answer: `{ kind, id }` of the row its dialog just wrote. A fresh
// object per write, so a dedup that returns an id seen before still lands.
// The page that asked re-reads on this rather than on the push frame alone,
// which a stubbed or disconnected server never sends.
const created = ref(null)

export const CREATE_KINDS = [
  { kind: 'task', labelKey: 'pipeline.pipeline_create_button.kind.task' },
  { kind: 'feature', labelKey: 'pipeline.pipeline_create_button.kind.feature' },
  { kind: 'defect', labelKey: 'pipeline.pipeline_create_button.kind.defect' },
].map(entry => Object.defineProperty(entry, 'label', {
  get() { return formatter().t(this.labelKey) },
  enumerable: true,
}))

export function usePipelineCreate() {
  function openCreate(kind, given = null) {
    opening.value += 1
    prefill.value = given
    creating.value = kind
  }
  function announceCreated(kind, id) {
    created.value = { kind, id }
  }
  return { creating, opening, prefill, openCreate, created, announceCreated }
}

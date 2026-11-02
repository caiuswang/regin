<script setup>
// Triage as a bottom sheet (design 2d): one report at a time, ‹ › to page, and
// the verbs as big buttons. Accept authors the fix task, exactly as A does on
// the rail (D6); Accept only is the secondary.
import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import Input from '../ui/Input.vue'
import FeaturePicker from './FeaturePicker.vue'
import DefectImages from '../defects/DefectImages.vue'
import DefectMergePicker from '../defects/DefectMergePicker.vue'
import DefectRefusal from '../defects/DefectRefusal.vue'
import { useDefectTriage, VERBS } from '../../composables/useDefectTriage'
import { invalidatePipelineCounts } from '../../composables/usePipelineCounts'
import { isProjectScope, isWorkspaceScope } from '../../composables/usePipelineScope'
import { defectRef, monthDay, reopenedLabel } from '../../utils/pipelineFormat'

const props = defineProps({
  scope: { type: String, default: '' },
})
const open = defineModel('open', { type: Boolean, default: false })
const emit = defineEmits(['changed'])
const { t } = useI18n()

const {
  items, total, loading, busy, error, refusal, notice, cursor, pending, blamed, focused,
  load, move, begin, submit, cancel, remedy,
} = useDefectTriage()
const allProjects = computed(() => isProjectScope(props.scope) || isWorkspaceScope(props.scope))

const value = ref('')
const field = ref(null)
const panel = ref(null)
const problem = computed(() => (pending.value ? VERBS[pending.value].invalid(value.value) : ''))

function onEscape(event) {
  if (event.key === 'Escape' && !pending.value) close()
}

watch(open, async (isOpen) => {
  if (!isOpen) {
    window.removeEventListener('keydown', onEscape)
    return
  }
  window.addEventListener('keydown', onEscape)
  cursor.value = 0
  cancel()
  await load()
  await nextTick()
  panel.value?.focus()
})
watch(pending, async (verb) => {
  value.value = ''
  if (!verb) return
  await nextTick()
  field.value?.focus()
})

function after(message) {
  if (!message && !notice.value) return
  invalidatePipelineCounts()
  emit('changed', message || '')
  if (message && !items.value.length) open.value = false
}

async function verb(chord) { after(await begin(chord)) }
async function confirm() { after(await submit(pending.value, value.value)) }
async function keep(id) { after(await submit('D', String(id))) }
async function onRemedy(r) { after(await remedy(r)) }
async function onNoticeRemedy(r) { after(await remedy(r, notice)) }

function close() {
  cancel()
  open.value = false
}
onBeforeUnmount(() => window.removeEventListener('keydown', onEscape))
</script>

<template>
  <Teleport to="body">
    <div v-if="open" class="ts-backdrop">
      <Button variant="ghost" class="ts-scrim" :aria-label="t('pipeline.triage_sheet.close_aria')"
              data-testid="triage-sheet-backdrop" @click="close"
      />
      <div
        ref="panel"
        class="ts"
        role="dialog"
        aria-modal="true"
        aria-labelledby="ts-title"
        tabindex="-1"
        data-testid="triage-sheet"
      >
        <span class="ts-grip" aria-hidden="true" />
        <header class="ts-head">
          <h2 id="ts-title" class="ts-title">{{ t('pipeline.defect_triage.title') }}</h2>
          <span v-if="items.length" class="ts-pos" data-testid="triage-sheet-position">
            {{ allProjects ? t('pipeline.triage_sheet.position_all', { n: cursor + 1, total })
              : t('pipeline.triage_sheet.position', { n: cursor + 1, total }) }}
          </span>
          <span class="ts-spacer" />
          <Button variant="secondary" size="icon" class="ts-page" :aria-label="t('pipeline.triage_sheet.prev_aria')"
                  :disabled="cursor === 0" @click="move(-1)"
          ><Icon name="chevron-left" :size="16" /></Button>
          <Button variant="secondary" size="icon" class="ts-page" :aria-label="t('pipeline.triage_sheet.next_aria')"
                  :disabled="cursor >= items.length - 1" @click="move(1)"
          ><Icon name="chevron-right" :size="16" /></Button>
        </header>

        <DefectRefusal v-if="notice" :refusal="notice" :busy="busy"
                       testid="triage-sheet-notice" @remedy="onNoticeRemedy" />
        <p v-if="loading" class="ts-muted">{{ t('common.status.loading') }}</p>
        <p v-else-if="error" class="ts-refusal" role="alert">{{ error }}</p>
        <p v-else-if="!focused" class="ts-muted">{{ t('pipeline.defect_triage.empty') }}</p>
        <div v-else class="ts-body">
          <div class="ts-meta">
            <router-link class="ts-id focus-visible:outline-2 focus-visible:outline-blue-500"
                         :to="`/defects/${focused.id}`" @click="close"
            >{{ defectRef(focused.id) }}</router-link>
            <template v-if="reopenedLabel(focused.round)">
              <span>{{ reopenedLabel(focused.round) }}</span>
              <span>·</span>
            </template>
            <span>{{ monthDay(focused.opened_at) }}</span>
          </div>
          <p class="ts-symptom">{{ focused.symptom }}</p>
          <pre v-if="focused.suspect_paths?.length" class="ts-paths">{{ focused.suspect_paths.join('\n') }}</pre>
          <DefectImages v-if="focused.attachments?.length" :key="`img-${focused.id}`" :defect="focused" />
          <div class="ts-field">
            <span class="ts-label">{{ t('pipeline.triage_sheet.blame_label') }}</span>
            <FeaturePicker :key="focused.id" v-model="blamed" :placeholder="t('pipeline.triage_sheet.search_placeholder')" :disabled="busy"
                           testid="triage-sheet-blame" />
          </div>
          <DefectMergePicker v-if="pending && VERBS[pending].picker" :key="`mp-${focused.id}`"
                             :defect="focused" :busy="busy" @confirm="keep" @cancel="cancel" />
          <form v-else-if="pending" class="ts-prompt" @submit.prevent="confirm">
            <label class="sr-only" for="ts-field">{{ t(VERBS[pending].promptKey) }}</label>
            <Input id="ts-field" ref="field" v-model="value" :placeholder="t(VERBS[pending].promptKey)"
                   :disabled="busy" class="ts-input"
            />
            <Button type="submit" :variant="pending === 'X' ? 'danger' : 'primary'" class="ts-big"
                    :disabled="busy || !!problem" :data-testid="`triage-sheet-confirm-${VERBS[pending].key}`"
            >{{ t('pipeline.defect_triage.confirm_decline') }}</Button>
          </form>
          <DefectRefusal v-if="refusal" :refusal="refusal" :busy="busy"
                         testid="triage-sheet-refusal" @remedy="onRemedy" />
        </div>

        <footer v-if="focused" class="ts-actions">
          <Button variant="primary" class="ts-big ts-accept" :disabled="busy"
                  data-testid="triage-sheet-accept" @click="verb('A')"
          >{{ t('pipeline.triage_sheet.accept_fix') }}</Button>
          <Button variant="secondary" class="ts-big ts-accept-only" :disabled="busy"
                  data-testid="triage-sheet-accept-only" @click="verb('Shift+A')"
          >{{ t('pipeline.defect_triage.verbs.accept_only') }}</Button>
          <Button variant="secondary" class="ts-big" :disabled="busy"
                  data-testid="triage-sheet-duplicate" @click="verb('D')"
          >{{ t('pipeline.triage_sheet.duplicate') }}</Button>
          <Button variant="secondary" class="ts-big" :disabled="busy"
                  data-testid="triage-sheet-snooze" @click="verb('S')"
          >{{ t('pipeline.defect_triage.verbs.snooze') }}</Button>
          <Button variant="danger" class="ts-big" :disabled="busy"
                  data-testid="triage-sheet-decline" @click="verb('X')"
          >{{ t('pipeline.defect_triage.verbs.decline') }}</Button>
        </footer>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.ts-backdrop {
    position: fixed; inset: 0; z-index: var(--z-modal, 50);
    background: rgb(15 23 42 / 0.45);
    display: flex; align-items: flex-end; justify-content: center;
}
.ts-backdrop .ts-scrim {
    position: absolute; inset: 0; width: 100%; height: 100%;
    border-radius: 0; background: transparent;
}
.ts {
    position: relative;
    width: 100%; max-width: 32rem; max-height: 88vh; overflow-y: auto;
    display: flex; flex-direction: column; gap: 0.85rem;
    background: var(--color-surface); color: var(--color-fg);
    border-radius: 1.25rem 1.25rem 0 0;
    padding: 0.5rem 1rem calc(1rem + env(safe-area-inset-bottom));
    outline: none;
}
.ts-grip { align-self: center; width: 2.5rem; height: 4px; border-radius: 999px; background: var(--color-border-strong); }
.ts-head { display: flex; align-items: center; gap: 0.5rem; }
.ts-title { font-size: 16px; font-weight: 700; }
.ts-pos { font-size: 13px; color: var(--color-fg-muted); }
.ts-spacer { flex: 1; }
.ts-head .ts-page { width: 44px; height: 44px; }
.ts-body { display: flex; flex-direction: column; gap: 0.7rem; }
.ts-meta { display: flex; gap: 0.45rem; font-size: 12.5px; color: var(--color-fg-faint); }
.ts-id { font-family: var(--font-mono, monospace); font-weight: 700; color: var(--color-fg); text-decoration: none; }
.ts-symptom { font-size: 15px; line-height: 1.5; overflow-wrap: anywhere; }
.ts-paths {
    margin: 0; padding: 0.6rem 0.75rem; border-radius: var(--radius-lg);
    background: var(--color-surface-2); font-size: 12px; color: var(--color-fg-muted);
    white-space: pre-wrap; overflow-wrap: anywhere;
}
.ts-field { display: flex; flex-direction: column; gap: 0.35rem; }
.ts-label { font-size: 12.5px; font-weight: 600; color: var(--color-fg-muted); }
.ts-prompt { display: flex; flex-direction: column; gap: 0.5rem; }
.ts-prompt .ts-input { min-height: 44px; }
.ts-refusal {
    border-radius: var(--radius-lg); background: var(--color-danger-soft);
    padding: 0.4rem 0.65rem; font-size: 12px; color: var(--color-danger);
}
.ts-actions .ts-accept-only { grid-column: 1 / -1; }
.ts-muted { font-size: 13px; color: var(--color-fg-muted); }
.ts-actions {
    display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 0.5rem;
    border-top: 1px solid var(--color-border); padding-top: 0.75rem;
}
.ts-actions .ts-big, .ts-prompt .ts-big { height: auto; min-height: 44px; font-size: 14px; }
.ts-actions .ts-accept { grid-column: 1 / -1; min-height: 52px; font-size: 15px; }
</style>

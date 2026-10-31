<script setup>
// What a run of the task being composed is told besides the operator's own
// words. The chips follow the fields that decide which blocks attach
// (project, feature, stage); the full preview is built on demand with the
// body as typed so far.
import { computed, ref, useId, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import PromptSegments from './PromptSegments.vue'
import { attachedSurfaces, draftPreviewPayload, surfaceDescription, surfaceLabel }
  from '../../utils/promptSegments.js'
import { useAnchoredTip } from '../../composables/useAnchoredTip.js'

const props = defineProps({
  draft: { type: Object, required: true },
  active: { type: Boolean, default: true },
})

const { t, te } = useI18n()
const chips = ref(null)
const full = ref(null)
const showFull = ref(false)
const error = ref('')
const { host, tip, show, hide, tipId } = useAnchoredTip(`tab-tip-${useId()}`)

// The chips and the full preview answer different questions, so each keeps
// its own sequence: one superseding the other would discard a live answer.
function latest() {
  let seq = 0
  return async (withBody) => {
    const mine = ++seq
    error.value = ''
    try {
      const body = await api.post('/tasks/prompt-preview', draftPreviewPayload(props.draft, withBody))
      return mine === seq ? body : undefined
    } catch (e) {
      if (mine === seq) error.value = e?.message || String(e)
      return undefined
    }
  }
}
const fetchChips = latest()
const fetchFull = latest()

const shape = computed(() => JSON.stringify(draftPreviewPayload(props.draft, false)))

watch([shape, () => props.active], async ([, active]) => {
  showFull.value = false
  full.value = null
  chips.value = null
  if (!active) return
  chips.value = (await fetchChips(false)) ?? null
}, { immediate: true })

async function openFull() {
  if (showFull.value) { showFull.value = false; return }
  const body = await fetchFull(true)
  if (body) { full.value = body; showFull.value = true }
}

const surfaces = computed(() => attachedSurfaces(chips.value?.segments || []))
const i18n = { t, te }
</script>

<template>
  <div ref="host" class="tab" data-testid="composer-attached-blocks">
    <div class="tab-row">
      <span class="tab-lead">{{ t('pipeline.prompt_segments.attached_lead') }}</span>
      <span v-for="s in surfaces" :key="s" class="tab-chip" tabindex="0"
            data-testid="composer-attached-block" :data-surface="s"
            :aria-describedby="tip ? tipId : undefined"
            @mouseenter="show($event, surfaceDescription(s, chips.catalog, i18n))"
            @focus="show($event, surfaceDescription(s, chips.catalog, i18n))"
            @mouseleave="hide" @blur="hide">{{ surfaceLabel(s, chips.catalog, i18n) }}</span>
      <Button variant="link" size="sm" :aria-expanded="showFull" data-testid="composer-preview-full"
              @click="openFull">
        {{ showFull ? t('pipeline.prompt_segments.hide_full') : t('pipeline.prompt_segments.preview_full') }}
      </Button>
    </div>
    <div v-if="tip" :id="tipId" role="tooltip" class="tab-tip"
         :style="{ left: `${tip.left}px`, top: `${tip.top}px` }">{{ tip.text }}</div>
    <p v-if="error" class="tab-error" role="alert">{{ t('pipeline.launch_prompt_preview.error', { error }) }}</p>
    <div v-if="showFull && full" class="tab-full" data-testid="composer-full-preview">
      <PromptSegments :preview="full" />
    </div>
  </div>
</template>

<style scoped>
.tab { position: relative; margin-top: 0.4rem; }
.tab-tip {
    position: absolute;
    z-index: var(--z-tooltip, 50);
    max-width: 22rem;
    padding: 0.3125rem 0.5rem;
    border-radius: var(--radius-md);
    background: var(--color-slate-900);
    color: var(--color-slate-50);
    box-shadow: var(--ds-shadow-md);
    font-family: inherit;
    font-size: 0.75rem;
    white-space: normal;
    pointer-events: none;
}
.tab-row {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.3rem 0.4rem;
    font-size: 0.75rem;
}
.tab-lead { color: var(--color-fg-muted); }
.tab-chip {
    padding: 0.05rem 0.45rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-sm);
    color: var(--color-fg);
    background: var(--color-bg-elevated, var(--color-bg));
    cursor: help;
}
.tab-chip:focus-visible { outline: 2px solid var(--color-accent, #3b82f6); }
.tab-error { font-size: 0.75rem; color: var(--color-danger); }
.tab-full {
    margin-top: 0.4rem;
    border: 1px solid var(--color-border);
    border-radius: var(--radius-md);
}
</style>

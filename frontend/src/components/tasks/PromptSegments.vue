<script setup>
// A launch prompt read as the blocks it was assembled from. Every view here
// is drawn from the one preview response it is handed, so the block view and
// the raw text can never disagree.
import { computed, ref, useId } from 'vue'
import { useI18n } from 'vue-i18n'
import Button from '../ui/Button.vue'
import { groupSegments, surfaceDescription, surfaceLabel, variableDescription }
  from '../../utils/promptSegments.js'
import { useAnchoredTip } from '../../composables/useAnchoredTip.js'

const props = defineProps({
  preview: { type: Object, required: true },
})

const { t, te, locale } = useI18n()
const raw = ref(false)
const collapsed = ref(new Set())
const copied = ref(false)
const { host, tip: shown, show, hide, tipId } = useAnchoredTip(`ps-tip-${useId()}`)

const groups = computed(() => groupSegments(props.preview.segments || []))
const catalog = computed(() => props.preview.catalog || {})

function label(surface) {
  return surfaceLabel(surface, catalog.value, { t, te })
}

function blockTitle(surface) {
  return surfaceDescription(surface, catalog.value, { t, te })
}

function tip(seg) {
  const description = variableDescription(seg, catalog.value, locale.value)
  return description
    ? t('pipeline.prompt_segments.from_var', { name: `{{${seg.variable}}}`, description })
    : t('pipeline.prompt_segments.from_var_bare', { name: `{{${seg.variable}}}` })
}

function toggle(key) {
  const next = new Set(collapsed.value)
  if (next.has(key)) next.delete(key)
  else next.add(key)
  collapsed.value = next
}

async function copy() {
  await navigator.clipboard.writeText(props.preview.prompt)
  copied.value = true
}
</script>

<template>
  <div ref="host" class="ps" data-testid="prompt-segments">
    <div class="ps-bar">
      <Button size="sm" variant="ghost" :aria-pressed="raw" data-pl-part="key" data-testid="prompt-segments-raw-toggle"
              @click="raw = !raw">
        {{ raw ? t('pipeline.prompt_segments.show_blocks') : t('pipeline.prompt_segments.show_raw') }}
      </Button>
      <Button size="sm" variant="ghost" data-pl-part="key" data-testid="prompt-segments-copy" @click="copy">
        {{ copied ? t('pipeline.prompt_segments.copied') : t('pipeline.prompt_segments.copy') }}
      </Button>
    </div>
    <pre v-if="raw" class="ps-raw" data-testid="launch-prompt-text">{{ preview.prompt }}</pre>
    <ol v-else class="ps-blocks">
      <li v-for="group in groups" :key="group.key" class="ps-block"
          data-testid="prompt-block" :data-surface="group.surface">
        <Button variant="ghost" size="sm" class="ps-head focus-visible:outline-2 focus-visible:outline-blue-500"
                :aria-expanded="!collapsed.has(group.key)" :title="blockTitle(group.surface)"
                data-testid="prompt-block-head" @click="toggle(group.key)">
          <span class="ps-caret" aria-hidden="true">{{ collapsed.has(group.key) ? '▸' : '▾' }}</span>
          <span class="ps-label">{{ label(group.surface) }}</span>
        </Button>
        <div v-if="!collapsed.has(group.key)" class="ps-text"><template
          v-for="(seg, i) in group.segments" :key="i"><mark
            v-if="seg.variable && seg.text.trim()" class="ps-var" tabindex="0" data-testid="prompt-var"
            :data-variable="seg.variable" :aria-describedby="shown ? tipId : undefined"
            @mouseenter="show($event, tip(seg))" @focus="show($event, tip(seg))"
            @mouseleave="hide" @blur="hide">{{ seg.text }}</mark><template
            v-else>{{ seg.text }}</template></template></div>
      </li>
    </ol>
    <div v-if="shown" :id="tipId" role="tooltip" class="ps-tip"
         :style="{ left: `${shown.left}px`, top: `${shown.top}px` }">{{ shown.text }}</div>
  </div>
</template>

<style scoped>
.ps { position: relative; min-width: 0; }
.ps-tip {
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
.ps-bar {
    display: flex;
    justify-content: flex-end;
    gap: 0.25rem;
    padding: 0.35rem 0.6rem;
    border-top: 1px solid var(--color-border-subtle);
}
.ps-raw, .ps-text {
    margin: 0;
    font-family: var(--font-mono, monospace);
    font-size: 12px;
    line-height: 1.5;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
}
.ps-raw {
    padding: 0.6rem 0.9rem 0.8rem;
    max-height: 28rem;
    overflow: auto;
}
.ps-blocks {
    list-style: none;
    margin: 0;
    padding: 0 0.6rem 0.6rem;
    max-height: 28rem;
    overflow: auto;
}
.ps-block { border-top: 1px solid var(--color-border-subtle); }
.ps-head {
    display: flex;
    align-items: center;
    gap: 0.35rem;
    width: 100%;
    justify-content: flex-start;
    font-size: 0.75rem;
    font-weight: 600;
    color: var(--color-fg-muted);
}
.ps-caret { width: 0.8rem; }
.ps-text { padding: 0 0.3rem 0.5rem 1.45rem; }
.ps-var {
    background: color-mix(in srgb, var(--color-accent, #3b82f6) 16%, transparent);
    color: inherit;
    border-radius: 2px;
    cursor: help;
}
.ps-var:focus-visible { outline: 2px solid var(--color-accent, #3b82f6); }
</style>

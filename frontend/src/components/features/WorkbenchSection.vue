<script setup>
// One workbench section: a heading that discloses it, a one-line summary
// that stands in for it while it is folded, and the card it wraps.
//
// The card stays MOUNTED while folded (`v-show`): it reads its own list, and
// that read is what the summary and the workbench's nav count come from. A
// folded section that had not loaded would have nothing to summarise.
//
// The heading is this wrapper's, so the wrapped card's own title is hidden —
// one heading per section, one place to click.
import { computed } from 'vue'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'

const props = defineProps({
  sectionKey: { type: String, required: true },
  title: { type: String, required: true },
  summary: { type: String, default: '' },
  open: { type: Boolean, default: false },
})
const emit = defineEmits(['update:open'])
const bodyId = computed(() => `wb-body-${props.sectionKey}`)
</script>

<template>
  <section
    :id="`wb-section-${sectionKey}`" :class="['wbs', { 'is-open': open }]" :data-testid="`wb-section-${sectionKey}`"
    data-pl-part="section" :data-open="open ? '' : undefined"
  >
    <div class="wbs-head" data-pl-part="section-head">
      <h2 class="wbs-h">
        <Button
          variant="ghost" size="sm"
          class="wbs-toggle h-auto min-h-7 justify-start whitespace-normal py-1"
          :aria-expanded="open" :aria-controls="bodyId"
          :data-testid="`wb-toggle-${sectionKey}`"
          data-pl-part="section-toggle"
          @click="emit('update:open', !open)"
        >
          <Icon :name="open ? 'chevron-down' : 'chevron-right'" :size="13" />
          <span class="wbs-title" data-pl-part="section-title">{{ title }}</span>
          <span v-if="summary" class="wbs-summary" :data-testid="`wb-summary-${sectionKey}`" data-pl-part="section-summary">{{ summary }}</span>
        </Button>
      </h2>
      <!-- Mounted while folded too: a card may teleport its own controls in. -->
      <div v-if="$slots.aside" v-show="open" class="wbs-aside" data-pl-part="section-aside"><slot name="aside" /></div>
    </div>
    <div v-show="open" :id="bodyId" class="wbs-body" data-pl-part="section-body"><slot /></div>
  </section>
</template>

<style scoped>
/* Each section is a sheet: paper fill, a hairline frame, an ink rule on top
   (the design's `--card-top`), a serif heading. */
.wbs {
    min-width: 0; scroll-margin-top: 3.5rem;
    background: var(--color-surface);
    border: 1px solid var(--color-border); border-top: var(--skin-card-top, 1px solid var(--color-border));
    border-radius: 2px;
}
.wbs-head {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.75rem;
    padding: 0.75rem 1.125rem 0.75rem 0.75rem;
}
.wbs.is-open > .wbs-head {
    border-bottom: 1px solid var(--color-border-subtle);
}
.wbs-h { min-width: 0; flex: 1 1 auto; }
.wbs-toggle {
    flex-wrap: wrap; align-items: baseline; column-gap: 0.6rem; row-gap: 0.2rem;
    width: 100%; min-width: 0; text-align: left; color: var(--color-fg);
    padding-inline: 0.375rem;
}
.wbs-toggle:hover { background: none; }
.wbs-toggle > :first-child { align-self: center; color: var(--color-fg-faint); }
.wbs-title {
    font-family: var(--font-display); font-size: 26px; line-height: 1.1;
    font-weight: 400; color: var(--color-fg);
}
.wbs-summary {
    font-size: 12px; color: var(--color-fg-subtle); font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
}
.wbs-aside {
    flex: 0 1 auto; min-width: 0; max-width: 100%;
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.375rem; margin-left: auto;
}
/* The wrapped card is the sheet's body, not a second frame inside it. */
.wbs-body :deep(.card) {
    margin: 0; border: 0; border-radius: 0; box-shadow: none; background: transparent;
    padding: 1rem 1.125rem;
}
.wbs-body :deep(.card.is-workbench) { padding: 0; }
/* The wrapped card's own title: the heading above already names it. */
.wbs-body :deep(.card > :first-child h2),
.wbs-body :deep(.card > h2:first-child),
.wbs-body :deep(.card > :first-child h2 + p),
.wbs-body :deep(.card > h2:first-child + p) { display: none; }
</style>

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
  <section :id="`wb-section-${sectionKey}`" class="wbs" :data-testid="`wb-section-${sectionKey}`">
    <div class="wbs-head">
      <h2 class="wbs-h">
        <Button
          variant="ghost" size="sm"
          class="wbs-toggle h-auto min-h-7 justify-start whitespace-normal py-1"
          :aria-expanded="open" :aria-controls="bodyId"
          :data-testid="`wb-toggle-${sectionKey}`"
          @click="emit('update:open', !open)"
        >
          <Icon :name="open ? 'chevron-down' : 'chevron-right'" :size="13" />
          <span class="wbs-title">{{ title }}</span>
          <span v-if="summary" class="wbs-summary" :data-testid="`wb-summary-${sectionKey}`">{{ summary }}</span>
        </Button>
      </h2>
      <!-- Mounted while folded too: a card may teleport its own controls in. -->
      <div v-if="$slots.aside" v-show="open" class="wbs-aside"><slot name="aside" /></div>
    </div>
    <div v-show="open" :id="bodyId" class="wbs-body"><slot /></div>
  </section>
</template>

<style scoped>
.wbs { min-width: 0; scroll-margin-top: 3.5rem; }
.wbs-head {
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.25rem 0.75rem;
    border-top: 1px solid var(--color-border-strong);
    padding: 0.55rem 0;
}
.wbs-h { min-width: 0; flex: 1 1 auto; }
.wbs-toggle {
    flex-wrap: wrap; align-items: baseline; column-gap: 0.5rem; row-gap: 0.2rem;
    width: 100%; min-width: 0; text-align: left; color: var(--color-fg);
}
.wbs-toggle > :first-child { align-self: center; color: var(--color-fg-subtle); }
.wbs-title { font-size: 0.95rem; font-weight: 600; }
.wbs-summary {
    font-size: 12px; color: var(--color-fg-subtle); font-variant-numeric: tabular-nums;
    overflow-wrap: anywhere;
}
.wbs-aside {
    flex: 0 1 auto; min-width: 0; max-width: 100%;
    display: flex; flex-wrap: wrap; align-items: center; gap: 0.35rem; margin-left: auto;
}
.wbs-body { padding-bottom: 0.75rem; }
/* The wrapped card's own title: the heading above already names it. */
.wbs-body :deep(.card > :first-child h2),
.wbs-body :deep(.card > h2:first-child),
.wbs-body :deep(.card > :first-child h2 + p),
.wbs-body :deep(.card > h2:first-child + p) { display: none; }
</style>

<script setup>
import Icon from '../ui/Icon.vue'
import { isCodexPatch } from '../../utils/codexPatch.js'
import { computed } from 'vue'
import { isDeniedToolSpan, isErrorToolSpan, toolRowDotClass } from '../../utils/traceFormatters.js'
import { runStateOf } from '../../utils/liveRows.js'

// The node a conversation event hangs off the turn's spine. Positioning and
// the surface-colored gap live in the global `.spine-dot` rules; the per-kind
// fill comes straight off `toolRowDotClass` (denied → amber, failed/rejected
// → red, else `dotColor`), so the spine can never drift from the row colors.
//
// A span still in flight adds an expanding halo on top of that fill — the
// per-kind colour is what the dot MEANS and must survive; "unfinished" is a
// second axis, so it gets a second mark rather than overwriting the first.
// `state` is the ROW's reading (a subagent card is live when its agent is);
// the span's own state is the fallback for hosts that stamp none.
const props = defineProps({
  span: { type: Object, required: true },
  state: { type: String, default: '' },
})

const runState = computed(() => props.state || runStateOf(props.span))
const patchIcon = computed(() => {
  if (!isCodexPatch(props.span)) return null
  const files = props.span.attributes?.file_changes
  const icons = { add: 'plus', update: 'pencil', delete: 'trash', move: 'arrow-right' }
  return files?.length === 1 && Object.hasOwn(icons, files[0].op) ? icons[files[0].op] : 'file'
})
</script>

<template>
  <span
    class="spine-dot"
    :class="[patchIcon ? 'patch-node' : toolRowDotClass(span), runState ? 'spine-dot-run' : '']"
    :data-run-state="runState || undefined"
    :data-error="patchIcon && !isDeniedToolSpan(span) && (isErrorToolSpan(span) || span.status_code === 'ERROR') || undefined"
    aria-hidden="true"
  >
    <Icon v-if="patchIcon" :name="patchIcon" :size="14" />
    <span v-else class="spine-dot-core"></span>
  </span>
</template>

<style scoped>
.patch-node {
  display: grid;
  place-items: center;
  background: var(--color-surface);
  color: var(--color-warning-strong);
  box-shadow: 0 0 0 3px var(--color-surface);
}
.patch-node[data-error] { color: var(--color-danger-strong); }
</style>

<script setup>
// The "this has not finished" marker for one span, shared by every desktop
// projection of the feed (conversation spine, timeline spine) so a reader who
// switches view mode does not lose the one row that is still moving.
//
// Three states, never one: a running tool is the agent moving on its own, a
// parked question is blocked on the reader, and a queued call is one the
// model asked for that the harness has not started. They get emerald, amber
// and slate respectively, following the attention ramp the session switcher
// states — amber is the only colour allowed to demand action, so it must
// stay scarce, and queued must not read as motion at all.
//
// `folded` is the same two states seen from a COLLAPSED ancestor: the work is
// real but it is not this row's own, so it renders as an outline rather than a
// fill. Without it a collapsed tree node hides the only row still moving, and
// the marker is worth least exactly when the reader cannot see the row.
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { runStateOf } from '../utils/liveRows.js'

const props = defineProps({
  span: { type: Object, default: null },
  // Explicit override for a caller that derived the state itself (a collapsed
  // subtree rollup). Falls back to the span's own state.
  state: { type: String, default: '' },
  folded: { type: Boolean, default: false },
})

const resolved = computed(() => props.state || runStateOf(props.span))
const { t } = useI18n()
const label = computed(() => (props.folded
  ? t(`misc.span_running_tag.folded_label.${resolved.value}`)
  : t(`misc.span_running_tag.label.${resolved.value}`)))
const title = computed(() => (props.folded
  ? t(`misc.span_running_tag.folded_title.${resolved.value}`)
  : t(`misc.span_running_tag.title.${resolved.value}`)))
</script>

<template>
  <span
    v-if="resolved"
    class="span-running-tag"
    :class="[`span-running-tag--${resolved}`, folded ? 'span-running-tag--folded' : '']"
    :data-run-state="resolved"
    :data-run-folded="folded || undefined"
    data-testid="span-running-tag"
    :title="title"
  >
    <span class="span-running-pip" aria-hidden="true"></span>
    {{ label }}
  </span>
</template>

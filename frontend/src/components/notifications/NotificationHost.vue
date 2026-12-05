<script setup>
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import NotificationToast from './NotificationToast.vue'
import ApprovalDeliveryError from './ApprovalDeliveryError.vue'
import { useBreakpoint } from '../../composables/useBreakpoint'
import { useNotificationCenter } from '../../composables/useNotificationCenter'

// Tier 2. Where the stack lives: bottom-right on desktop (the top of the
// content pane belongs to the tier-1 banner), one sheet under the status bar
// on a phone (a column of cards there would bury the page).
// `fold`, not `drop`, for ✕ and Open: neither marks the message read, so it
// stays counted in the Inbox badge. `drop` is for messages that are no longer
// unread.
const { toasts, fold, markRead, onOpen, popoutVisible } = useNotificationCenter()
const router = useRouter()
// Matches the shell's own `max-width: 767px` mobile branch in AppLayout.
const { isMdUp } = useBreakpoint()
const isMobile = computed(() => !isMdUp.value)

// A phone shows one at a time; the rest are already counted in the badge.
const visible = computed(() => (isMobile.value ? toasts.value.slice(0, 1) : toasts.value))

function open(message) {
  fold(message.id)
  router.push(message.trace_id ? `/trace/sessions/${message.trace_id}` : '/inbox')
}

// Clicking the OS notification lands on the same place as "Open in trace".
onOpen(open)
</script>

<template>
  <div class="toast-host" :class="{ 'toast-host-mobile': isMobile }" aria-live="polite">
    <ApprovalDeliveryError v-if="!popoutVisible" />
    <NotificationToast
      v-for="message in visible"
      :key="message.id"
      :message="message"
      @open="open"
      @mark-read="markRead"
      @dismiss="fold"
    />
  </div>
</template>

<style scoped>
/* Bottom-right on desktop, not top-right: the tier-1 banner occupies the top
   of the content pane, and a stack overlapping it hides the very control that
   dismisses it. Toasts are also the lower tier — they should not sit on top of
   the thing that stopped the agent. */
.toast-host {
  position: fixed;
  right: 1.25rem;
  /* Clears the capture bubble, which owns this corner. */
  bottom: calc(1.25rem + var(--fab-corner-reserve));
  z-index: 55;
  width: min(24.5rem, calc(100vw - 2.5rem));
  max-height: calc(100vh - 2.5rem);
  display: flex;
  flex-direction: column;
  align-items: stretch;
  gap: 0.625rem;
  overflow: hidden;
  /* The stack is a floating layer over the page: only the cards inside it
     take clicks, never the empty column between them. */
  pointer-events: none;
}

/* On a phone the toast is a sheet under the status bar, where a notification
   is expected to come from — and where a thumb is not about to tap it. */
.toast-host-mobile {
  right: 0.75rem;
  left: 0.75rem;
  top: 0.75rem;
  /* Top-anchored: nothing to clear up here. */
  bottom: auto;
  width: auto;
}
</style>

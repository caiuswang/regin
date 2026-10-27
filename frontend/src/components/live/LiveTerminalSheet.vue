<script setup>
// Raw-terminal-peek sheet body for the /live card. One-shot GET on open
// (+ manual refresh) — deliberately NOT a live stream. Fills the one gap the
// structured tail above can't: harness-only interactions (slash commands,
// the composer's insert-mode hint, the box-drawn status line) that never
// produce a span because they never leave the Claude Code TUI. `html` is
// already-converted (server-side ansi_html.convert()) markup — safe to drop
// straight into the DOM since every literal screen character was escaped
// before the wrapping <span>/<a> tags were added.
//
// The pane's BOTTOM is the live status — the prompt, the spinner, the
// composer's insert-mode hint — so `.live-term-body` is its own scroll
// region (not left to the outer sheet) and always opens scrolled to its
// bottom, the same follow-tail idiom LiveSessionView uses for the main tail.
import { useI18n } from 'vue-i18n'
import { ref, computed, nextTick, onMounted } from 'vue'
import { RouterLink } from 'vue-router'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'

const props = defineProps({
  sessionId: { type: String, default: '' },
  bridgePane: { type: String, default: '' },
})

// The live terminal is admin-only (the socket refuses everyone else), so an
// editor offered the link would only bounce off the route guard. This snapshot
// itself stays available to them.
const { t } = useI18n()
const canOperate = computed(() => api.getStoredUser()?.role === 'admin')

const html = ref('')
const phase = ref('loading') // loading | ready | failed
const detail = ref('')
const termBodyEl = ref(null)

async function fetchScreen() {
  phase.value = 'loading'
  let res = null
  try {
    res = await api.get(`/sessions/${props.sessionId}/bridge-screen`)
  } catch { res = null }
  if (res && res.ok) {
    html.value = res.html
    phase.value = 'ready'
  } else {
    html.value = ''
    phase.value = 'failed'
    detail.value = res?.detail || t('sessions.live_terminal_sheet.capture_failed')
  }
  await nextTick()
  const el = termBodyEl.value
  if (el) el.scrollTop = el.scrollHeight
}

onMounted(fetchScreen)
</script>

<template>
  <div class="live-term-sheet" data-testid="live-terminal-sheet">
    <div class="live-term-toolbar">
      <span class="live-term-hint">{{ t('sessions.live_terminal_sheet.hint') }}</span>
      <Button
        v-if="canOperate && sessionId"
        :as="RouterLink"
        :to="`/terminal/${sessionId}`"
        variant="secondary"
        size="sm"
        class="live-term-live-cta"
        data-testid="live-terminal-open-live"
      >
        <Icon name="terminal" :size="12" />
        {{ t('sessions.live_terminal_sheet.live_terminal') }} ↗
      </Button>
      <Button
        variant="ghost"
        size="sm"
        class="live-term-refresh"
        :loading="phase === 'loading'"
        data-testid="live-terminal-refresh"
        @click="fetchScreen"
      >
        <Icon name="refresh-cw" :size="12" /> <span>{{ t('sessions.live_terminal_sheet.refresh') }}</span>
      </Button>
    </div>
    <pre
      v-if="html"
      ref="termBodyEl"
      class="live-term-body"
      data-testid="live-terminal-body"
      v-html="html"
    ></pre>
    <!-- A 200 with empty html is a live pane with nothing on it — the empty
         state, not a blank <pre> that reads as a broken capture. -->
    <p
      v-else-if="phase === 'ready'"
      class="live-empty"
      data-testid="live-terminal-empty"
    >{{ t('sessions.live_terminal_sheet.empty') }}</p>
    <p
      v-else-if="phase === 'failed'"
      class="live-empty"
      data-testid="live-terminal-error"
    >{{ detail }}</p>
    <p v-if="bridgePane" class="live-term-foot">
      {{ t('sessions.live_terminal_sheet.foot', { pane: bridgePane }) }}
    </p>
  </div>
</template>

<script setup>
// What sits where the follow-up composer would, for a session that is over but
// that the CLI can still reopen. The two are mutually exclusive by
// construction: `bridge_reachable` and `resumable` are computed from one
// server-side branch, so a session is steerable OR continuable, never both.
//
// This exists because the ordinary way an SDK run ends is not an ending at
// all: stopping `regin serve` takes the child with it, and the operator is
// left on a conversation with no composer, no pane, and — until now — no way
// back into it except finding the id again in the /live launch sheet.
//
// Resume reuses the same route the sheet posts to, with the session's own cwd
// and model: `claude --resume` resolves the id relative to the working
// directory, and a continuation that silently changed model is not something
// the operator asked for — unless they picked one for this resume in the
// header's session settings (`useResumeSettingsDraft`); that draft rides this
// launch and nothing else.
//
// It does NOT navigate. The resumed run keeps the child's session id
// (`fork_session=False`), so the conversation continues under the id this page
// is already open on — walking the operator to /live would move them off the
// thread they are reading to show them the same one. Instead the launch emits
// `resumed`, and the host reloads: the server clears `ended_at` before it
// answers, which is what re-arms the suspended live poll and swaps this bar
// for the composer in place.
import { ref, computed } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import Button from '../ui/Button.vue'
import Icon from '../ui/Icon.vue'
import { endedReasonLabel } from '../../utils/endedReason.js'
import { useResumeSettingsDraft } from '../../composables/useResumeSettingsDraft.js'
import { turnOptionLabel } from '../../utils/launchVocabulary.js'

const props = defineProps({
  sessionId: { type: String, required: true },
  // { cwd, model, endedReason } off the session row — the launch inputs plus
  // the reason to show for why this conversation stopped.
  context: { type: Object, default: () => ({}) },
})

const emit = defineEmits(['resumed'])
const i18n = useI18n()
const { t } = i18n
const endedReason = computed(() => endedReasonLabel(i18n, props.context.endedReason))
const { draftFor, clearDraft } = useResumeSettingsDraft()
const draft = computed(() => draftFor(props.sessionId))
const draftSummary = computed(() => Object.entries(draft.value).map(([key, value]) => turnOptionLabel(t, key, value)).join(' · '))
const busy = ref(false)
const refusal = ref(null)
const refusalText = computed(() => refusal.value && (refusal.value.text || t(refusal.value.key)))

async function resume() {
  if (busy.value) return
  busy.value = true
  refusal.value = null
  try {
    const data = await api.post('/agent-runs', {
      resume: props.sessionId,
      cwd: props.context.cwd || undefined,
      model: props.context.model || undefined,
      ...draft.value,
    })
    if (!data.launched) {
      refusal.value = { text: data.detail, key: 'sessions.resume_session_bar.refused' }
      busy.value = false
      return
    }
    // Stays busy on the way out, with no `finally` to clear it: the host's
    // reload is what retires this bar, and re-enabling the button in that gap
    // would offer a second launch of a session that is now live.
    clearDraft(props.sessionId)
    emit('resumed')
  } catch (e) {
    refusal.value = { text: e?.message, key: 'sessions.resume_session_bar.failed' }
    busy.value = false
  }
}
</script>

<template>
  <div class="resume-bar" data-testid="resume-session-bar">
    <div class="resume-bar-copy">
      <Icon name="refresh-cw" :size="16" class="shrink-0 opacity-70" />
      <span>
        {{ endedReason ? t('sessions.resume_session_bar.ended_reason', { reason: endedReason }) : t('sessions.resume_session_bar.ended') }}
      </span>
    </div>
    <span v-if="draftSummary" class="resume-bar-draft" data-testid="resume-settings-draft">
      {{ t('sessions.resume_session_bar.with_settings', { settings: draftSummary }) }}
    </span>
    <Button
      variant="secondary"
      size="sm"
      :disabled="busy"
      data-testid="resume-session-button"
      @click="resume"
    >{{ busy ? t('sessions.resume_session_bar.resuming') : t('sessions.resume_session_bar.resume') }}</Button>
    <p v-if="refusal" class="resume-bar-refusal" role="alert">{{ refusalText }}</p>
  </div>
</template>

<style scoped>
.resume-bar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 0.625rem;
  padding: 0.625rem 0.875rem;
  border-top: 1px solid var(--color-border);
  background: var(--color-surface);
  font-size: 0.8125rem;
  color: var(--color-fg-muted);
}
.resume-bar-copy {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  flex: 1 1 16rem;
  min-width: 0;
}
.resume-bar-draft {
  font-family: var(--font-mono, monospace);
  color: var(--color-fg);
}
.resume-bar-refusal {
  flex: 1 1 100%;
  margin: 0;
  color: var(--color-danger);
}
</style>

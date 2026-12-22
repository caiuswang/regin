<script>
import { reactive } from 'vue'

// Per session id: the key whose apply is in flight, the live picks not yet
// applied, and each key's last error or acknowledgement. Module scope, so
// closing the panel or leaving the session and coming back neither re-arms
// Apply mid-request nor drops a draft or its error; keyed by session, so none
// of it is ever shown on another one.
const sessions = reactive({})

function stateFor(id) {
  if (!sessions[id]) sessions[id] = { applying: '', drafts: {}, errors: {}, notices: {} }
  return sessions[id]
}
</script>

<script setup>
import { ref, computed, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import api from '../../api'
import SessionConfigRow from './SessionConfigRow.vue'
import { turnOptionLabel } from '../../utils/launchVocabulary.js'
import { createSequencer, setInterests, useRealtime } from '../../composables/useRealtime'
import { useResumeSettingsDraft } from '../../composables/useResumeSettingsDraft.js'

const props = defineProps({
  sessionId: { type: String, required: true },
  fields: { type: Array, default: null },
})
const { t } = useI18n()
const { draftFor, setDraft } = useResumeSettingsDraft()

const config = ref(null)
const visibleSettings = computed(() => (config.value?.settings || [])
  .filter(setting => !props.fields || props.fields.includes(setting.key)))
const loadError = ref('')
const state = computed(() => sessions[props.sessionId] || stateFor(props.sessionId))
const applying = computed(() => state.value.applying)

const reads = createSequencer()
async function load(id) {
  const ticket = reads.claim()
  try {
    const data = await api.get(`/sessions/${encodeURIComponent(id)}/config`)
    if (id === props.sessionId) reads.commit(ticket, () => {
      config.value = data
      loadError.value = ''
    })
  } catch (e) {
    if (id === props.sessionId) reads.commit(ticket, () => {
      loadError.value = e?.message || t('sessions.session_config.load_failed')
    })
  }
}

watch(() => props.sessionId, (id) => {
  config.value = null
  loadError.value = ''
  if (id) { stateFor(id); load(id) }
}, { immediate: true })
watch(() => config.value?.provider === 'codex' && config.value.live && props.sessionId, (id, _, onCleanup) => {
  if (!id) return
  const key = Symbol('session-config')
  const refresh = () => load(id)
  const detach = useRealtime(key, {
    receive: () => {}, refresh, pollFallback: false, onSubscribed: refresh,
    onEvent: (name, frame) => {
      if (name === 'session_config_changed' && frame?.trace_id === id) refresh()
    },
  })
  setInterests(key, [`trace:${id}`])
  onCleanup(detach)
})
// An apply this mount did not start (it began before a close or a switch)
// is learned by re-reading once that request is answered.
watch(applying, (now, before) => { if (before && !now) load(props.sessionId) })

function draftOf(setting) {
  return setting.mode === 'resume'
    ? (draftFor(props.sessionId)[setting.key] || '')
    : (state.value.drafts[setting.key] || '')
}

function onDraft(setting, value) {
  const st = state.value
  delete st.errors[setting.key]
  delete st.notices[setting.key]
  if (setting.mode === 'resume') setDraft(props.sessionId, setting.key, value)
  else st.drafts[setting.key] = value
}

function settle(id, key, value, res, ticket) {
  const st = stateFor(id)
  if (res?.config && id === props.sessionId) reads.commit(ticket, () => { config.value = res.config })
  if (res?.applied) {
    delete st.drafts[key]
    if (!res.config?.settings.find(setting => setting.key === key)?.pending) {
      st.notices[key] = res.warning || t('sessions.session_config.applied', { value: turnOptionLabel(t, key, value) })
    }
  } else {
    st.errors[key] = res?.detail || res?.msg || t('sessions.session_config.apply_failed')
  }
}

async function apply(setting) {
  const id = props.sessionId
  const st = stateFor(id)
  const { key } = setting
  const value = st.drafts[key]
  if (st.applying || !value) return
  st.applying = key
  delete st.errors[key]
  delete st.notices[key]
  const ticket = reads.claim()
  let res
  try {
    res = await api.post(`/sessions/${encodeURIComponent(id)}/config`, { key, value })
  } catch (e) {
    res = { applied: false, detail: e?.message }
  }
  settle(id, key, value, res, ticket)
  st.applying = ''
}
</script>

<template>
  <section class="cfg-panel" data-testid="session-config-panel" :aria-label="t('sessions.session_config.title')">
    <p v-if="loadError" class="cfg-load-error" role="alert">{{ loadError }}</p>
    <p v-else-if="!config" class="cfg-loading">{{ t('sessions.session_config.loading') }}</p>
    <template v-else>
      <SessionConfigRow
        v-for="setting in visibleSettings"
        :key="`${sessionId}:${setting.key}`"
        :setting="setting"
        :draft="draftOf(setting)"
        :applying="applying === setting.key"
        :locked="!!applying && applying !== setting.key"
        :error="state.errors[setting.key] || ''"
        :notice="state.notices[setting.key] || ''"
        @update:draft="onDraft(setting, $event)"
        @apply="apply(setting)"
      />
    </template>
  </section>
</template>

<style scoped>
.cfg-panel {
  margin-top: 0.5rem;
  padding: 0.25rem 0.75rem;
  border: 1px solid var(--color-border);
  border-radius: 0.5rem;
  background: var(--color-surface);
  font-size: 0.8125rem;
  max-width: 40rem;
}
.cfg-loading { margin: 0.5rem 0; color: var(--color-fg-muted); }
.cfg-load-error { margin: 0.5rem 0; color: var(--color-danger); }
</style>

import { reactive } from 'vue'

// Settings an operator picked for a session's NEXT resume, keyed by that
// session's id. A draft is never the session's effective value — it only rides
// the resume launch — and it never follows the operator to another session.
// Module scope so the config panel (header) and the Resume bar (footer) share
// it without a common ancestor owning it.
const drafts = reactive({})

export function useResumeSettingsDraft() {
  const draftFor = (sessionId) => drafts[sessionId] || {}
  function setDraft(sessionId, key, value) {
    const next = { ...draftFor(sessionId) }
    if (value) next[key] = value
    else delete next[key]
    drafts[sessionId] = next
  }
  function clearDraft(sessionId) {
    delete drafts[sessionId]
  }
  return { draftFor, setDraft, clearDraft }
}

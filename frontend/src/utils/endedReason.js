import { translateOr } from '../i18n/instance.js'

// A session row's `ended_reason` is mostly a closed vocabulary (Claude Code's
// SessionEnd reasons plus regin's own launcher/reaper verdicts), but a failed
// run stamps its error text there too — that falls through verbatim.
export function endedReasonLabel(composer, reason) {
  if (!reason) return ''
  const slug = String(reason).toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '')
  return slug ? translateOr(composer, `sessions.ended_reason.${slug}`, reason) : reason
}

import { formatter } from '../i18n/active.js'

export function readableCodexText(text) {
  if (typeof text !== 'string') return ''
  return text.replace(/\bgAAAA[A-Za-z0-9_-]{60,}={0,2}/g,
    () => formatter().t('sessions.span_body.encrypted_collaboration'))
}

export function collaborationMessage(attributes = {}) {
  return readableCodexText(attributes.collaboration_message)
}

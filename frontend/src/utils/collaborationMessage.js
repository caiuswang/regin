import { formatter } from '../i18n/active.js'

export function readableCodexText(text) {
  if (typeof text !== 'string') return ''
  return text.replace(/\bgAAAA[A-Za-z0-9_-]{60,}={0,2}/g,
    () => formatter().t('sessions.span_body.encrypted_collaboration'))
}

export function collaborationMessageParts(attributes = {}) {
  const notice = text => ({ kind: 'notice', text })
  let parts
  if (Array.isArray(attributes.collaboration_parts)) {
    parts = attributes.collaboration_parts.map(part => part?.kind === 'text'
      ? { kind: 'text', text: readableCodexText(part.text) }
      : notice(formatter().t('sessions.span_body.encrypted_mail_part')))
  } else {
    parts = [{ kind: 'text', text: readableCodexText(attributes.collaboration_message) }]
    if (attributes.collaboration_message_encrypted) parts.push(notice(formatter().t('sessions.span_body.encrypted_collaboration')))
  }
  const visible = parts.filter(part => part.text.trim())
  if (!visible.length && attributes.collaboration_operation === 'agent_message') {
    return [notice(formatter().t('sessions.span_body.mail_body_missing'))]
  }
  return visible
}

export function collaborationMessage(attributes) {
  return collaborationMessageParts(attributes).map(part => part.text).join('\n\n')
}

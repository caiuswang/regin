import { formatter } from '../i18n/active.js'

export function readableCodexText(text) {
  if (typeof text !== 'string') return ''
  return text.replace(/\bgAAAA[A-Za-z0-9_-]{60,}={0,2}/g,
    () => formatter().t('sessions.span_body.encrypted_collaboration'))
}

const MAIL_HEADER = /^Message Type: (MESSAGE|NEW_TASK|FINAL_ANSWER)\r?\nTask name: ([^\r\n]+)\r?\nSender: ([^\r\n]+)\r?\nPayload:(?:\r?\n|$)/

function envelopeFor(attributes, firstPart) {
  if (attributes.collaboration_operation !== 'agent_message' || firstPart?.kind !== 'text') return null
  const match = MAIL_HEADER.exec(firstPart.text)
  const recipients = attributes.collaboration_recipients
  if (!match || !Array.isArray(recipients) || recipients.length !== 1 ||
      match[2] !== recipients[0] || match[3] !== attributes.collaboration_sender) return null
  return match
}

export function collaborationLetter(attributes = {}) {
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
  const envelope = envelopeFor(attributes, parts[0])
  if (envelope) parts[0].text = parts[0].text.slice(envelope[0].length)
  const visible = parts.filter(part => part.text.trim())
  if (!visible.length && attributes.collaboration_operation === 'agent_message') {
    visible.push(notice(formatter().t('sessions.span_body.mail_body_missing')))
  }
  return { messageType: envelope?.[1], parts: visible }
}

export function collaborationMessage(attributes) {
  const { messageType, parts } = collaborationLetter(attributes)
  return [messageType, ...parts.map(part => part.text)].filter(Boolean).join('\n\n')
}

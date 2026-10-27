import { translateOr } from '../i18n/instance.js'

// Status/kind words the server sends as bare identifiers. A word outside the
// vocabulary renders as sent.
export function enumLabel(composer, group, value) {
  if (value == null || value === '') return ''
  return translateOr(composer, `common.enum.${group}.${value}`, String(value))
}

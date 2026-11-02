// Pulling files out of the three gestures that can carry one, and getting
// their bytes into the shape the api client sends.
//
// Two extractors because the two consumers accept different things: a
// pipeline row (`useAttachments`) takes any file as an attachment, while the
// bridge's `useImagePaste` stages pictures for a live prompt and nothing else.

import { formatter } from '../i18n/active.js'

// What the server's `sniff_media_type` recognises. An svg or a bmp is a file
// to the server, so a held one is shown as a file card, not a thumbnail.
const SNIFFED_IMAGE_TYPES = new Set(['image/png', 'image/jpeg', 'image/gif', 'image/webp'])

function filesFrom(source, accept) {
  const out = []
  for (const item of source?.items || []) {
    if (item.kind === 'file' && accept(item.type || '')) {
      const file = item.getAsFile()
      if (file) out.push(file)
    }
  }
  if (out.length) return out
  for (const file of source?.files || []) {
    if (accept(file.type || '')) out.push(file)
  }
  return out
}

/**
 * Every file in `source` — a ClipboardEvent's `clipboardData`, a
 * DataTransfer, or a file input element.
 *
 * A paste carries `items`, a drop and a file input carry `files`. Reading both
 * keeps one extractor for all three triggers. Empty is how a caller knows to
 * leave a text paste alone: plain text arrives as `string` items, never files.
 */
export function attachmentFilesFrom(source) {
  return filesFrom(source, () => true)
}

/** The image files in `source`, for the bridge composers. */
export function imageFilesFrom(source) {
  return filesFrom(source, (type) => type.startsWith('image/'))
}

/** The kind the server will most likely give `file`; its answer replaces this once uploaded. */
export function guessKind(file) {
  return SNIFFED_IMAGE_TYPES.has(file?.type) ? 'image' : 'file'
}

// Bare base64 — the api client sends JSON, and both ingest endpoints speak
// base64 rather than multipart.
export function toBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onerror = () => reject(new Error(formatter().t('misc.image_files.read_failed')))
    // `result` is a data: URL; everything after the comma is the payload.
    reader.onload = () => resolve(String(reader.result).split(',')[1] || '')
    reader.readAsDataURL(file)
  })
}

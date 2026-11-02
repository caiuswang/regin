// Attachment references in a body, resolved for display.
//
//   ![alt](image:N)        — a picture; drawn as a file chip if N is a file
//   [label](attachment:N)  — a file chip (with a thumbnail when N is a picture)
//
// `N` is the attachment's `idx`, which the server never reuses — so a
// reference names the same bytes for as long as they exist. It is NOT a URL:
// the bytes endpoint is authenticated and neither an `<img>` nor an `<a>` can
// attach the header, which is why `useAttachments` pulls every picture through
// the api client into an object URL, why a chip downloads through
// `downloadAttachment`, and why the reference has to be rewritten here rather
// than being an href the browser could follow on its own.
//
// Display only. A run still receives every image beside its prompt, referenced
// or not — making a reference decide delivery is a contract change this
// deliberately does not make.

import { formatter } from '../i18n/active.js'
import { fmtBytes } from './traceFormatters.js'

const IMAGE_REF = /!\[([^\]]*)\]\(image:(\d+)\)/g
const ATTACHMENT_REF = /(!?)\[([^\]]*)\]\((image|attachment):(\d+)\)/g

export function imageRefHint() {
  return formatter().t('pipeline.task_body_images.ref_hint')
}

function refMatches(markdown) {
  return [...(markdown || '').matchAll(ATTACHMENT_REF)]
    .filter(m => (m[3] === 'image') === (m[1] === '!'))
}

/** Every `idx` an `![](image:N)` or `[…](attachment:N)` in `markdown` names. */
export function attachmentRefsIn(markdown) {
  return new Set(refMatches(markdown).map(m => Number(m[4])))
}

/** `text` cut into `{ text }` runs and the `{ idx, alt }` image references between them. */
export function splitImageRefs(text) {
  const out = []
  let at = 0
  for (const m of (text || '').matchAll(IMAGE_REF)) {
    if (m.index > at) out.push({ text: text.slice(at, m.index) })
    out.push({ idx: Number(m[2]), alt: m[1] })
    at = m.index + m[0].length
  }
  if (at < (text || '').length) out.push({ text: text.slice(at) })
  return out
}

function linkLabel(filename) {
  return (filename || '').replace(/[[\]\\]/g, '\\$&')
}

/** The reference for one attached `{ idx, kind, filename }`. */
export function attachmentRef(taken) {
  return taken.kind === 'file'
    ? `[${linkLabel(taken.filename)}](attachment:${taken.idx})`
    : `![](image:${taken.idx})`
}

/**
 * The references for a set of freshly attached `{ idx, kind, filename }`,
 * each on its own line.
 *
 * One block for the whole gesture, never one insert per file: a caller reads
 * the caret off the live textarea and Vue has not flushed the previous write
 * by the next iteration, so a second insert lands at the ORIGINAL caret and a
 * two-image paste comes out reversed.
 */
export function attachmentRefBlock(taken) {
  return (taken || []).map(item => `\n${attachmentRef(item)}\n`).join('')
}

/** The regex that finds every reference to `idx`, with the line breaks a paste put around it. */
export function citationOf(idx) {
  return new RegExp(`\\n?(?:!\\[[^\\]]*\\]\\(image:${idx}\\)|\\[[^\\]]*\\]\\(attachment:${idx}\\))\\n?`, 'g')
}

function escapeHtml(s) {
  return String(s ?? '').replace(/[&<>"']/g, c => (
    { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]))
}

/**
 * The inline HTML a chip renders as. `MarkdownContent` downloads through the
 * authenticated client on a click carrying `data-attachment-path`; a held
 * file has no path and its object URL downloads on its own.
 */
export function chipHtml(item) {
  const name = escapeHtml(item.filename || item.name)
  const href = item.path ? `/api${item.path}` : item.url
  const thumb = item.kind === 'image' && item.url
    ? `<img class="att-chip-thumb" src="${escapeHtml(item.url)}" alt="">` : ''
  const path = item.path ? ` data-attachment-path="${escapeHtml(item.path)}"` : ''
  const size = item.byteSize ? `<span class="att-chip-size">${escapeHtml(fmtBytes(item.byteSize))}</span>` : ''
  return `<a class="att-chip" href="${escapeHtml(href || '#')}" download="${name}"${path}`
    + ` data-idx="${item.idx}" data-testid="attachment-chip">${thumb}`
    + `<span class="att-chip-name">${name}</span>${size}</a>`
}

function detached(form, idx) {
  const key = form === 'image' ? 'pipeline.task_body_images.detached' : 'pipeline.task_body_images.detached_file'
  return `*(${formatter().t(key, { idx })})*`
}

/**
 * `markdown` with every reference pointing at something renderable.
 *
 * A reference to an attachment that is no longer there becomes visible text
 * rather than a broken `<img>` or a dead link: the author needs to see that it
 * went, and a silently missing picture reads as a rendering bug instead of a
 * deleted file.
 */
export function resolveAttachmentRefs(markdown, items) {
  if (!markdown) return ''
  const byIdx = {}
  for (const item of items || []) {
    if (item.idx !== null && item.idx !== undefined) byIdx[item.idx] = item
  }
  return markdown.replace(ATTACHMENT_REF, (whole, bang, alt, form, idx) => {
    if ((form === 'image') !== (bang === '!')) return whole
    const item = byIdx[idx]
    if (!item) return detached(form, idx)
    if (form === 'image' && item.kind !== 'file') {
      return item.url ? `![${alt}](${item.url})` : detached(form, idx)
    }
    return chipHtml(item)
  })
}

// What the overview reads out of a spec's markdown: a one-sentence summary
// and its length. Read-only derivations of
// `features.body` — nothing here is stored, and a spec that does not have
// the part simply yields none.

const HEADING = /^(#{1,6})\s+(.*)$/
const FENCE = /^\s*(```|~~~)/

// Inline markdown a summary should not carry as literal punctuation.
function plain(text) {
  return text
    .replace(/!\[[^\]]*\]\([^)]*\)/g, '')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/[*_`]+/g, '')
    .replace(/\s+/g, ' ')
    .trim()
}

function isProse(line) {
  return !HEADING.test(line) && !/^\s*([-*+>|]|\d+[.)])\s?/.test(line) && !FENCE.test(line)
}

/** The first sentence of the first prose paragraph. */
export function specSummary(body) {
  let fenced = false
  const para = []
  for (const line of (body || '').split('\n')) {
    if (FENCE.test(line)) { fenced = !fenced; if (para.length) break; continue }
    if (fenced) continue
    if (!line.trim()) { if (para.length) break; continue }
    if (!isProse(line)) { if (para.length) break; continue }
    para.push(line.trim())
  }
  const text = plain(para.join(' '))
  const end = text.search(/[。！？]|[.!?](\s|$)/)
  return end < 0 ? text : text.slice(0, end + 1)
}

/** Words, counting each CJK character as one. */
export function wordCount(body) {
  return ((body || '').match(/[㐀-鿿]|[A-Za-z0-9_'-]+/g) || []).length
}

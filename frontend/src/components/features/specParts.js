// What the overview reads out of a spec's markdown: a one-sentence summary,
// the acceptance items, and its length. Read-only derivations of
// `features.body` — nothing here is stored, and a spec that does not have
// the part simply yields none.

const HEADING = /^(#{1,6})\s+(.*)$/
const ACCEPTANCE = /^(验收|acceptance|done when)\b/i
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

/**
 * The acceptance items under the spec's acceptance heading (`验收`,
 * `Acceptance`, `Done when`): every Gherkin `Scenario:` name, else every list
 * item. The section ends at the next heading of the same or a higher level.
 */
export function acceptanceItems(body) {
  const lines = (body || '').split('\n')
  let level = 0
  let fenced = false
  const scenarios = []
  const bullets = []
  for (const line of lines) {
    if (!fenced) {
      const h = HEADING.exec(line)
      if (h) {
        if (level && h[1].length <= level) break
        if (!level && ACCEPTANCE.test(h[2].trim())) level = h[1].length
        continue
      }
    }
    if (FENCE.test(line)) { fenced = !fenced; continue }
    if (!level) continue
    const scenario = /^\s*Scenario(?: Outline)?:\s*(.+)$/.exec(line)
    if (scenario) { scenarios.push(plain(scenario[1])); continue }
    const bullet = !fenced && /^\s*(?:[-*+]|\d+[.)])\s+(.+)$/.exec(line)
    if (bullet) bullets.push(plain(bullet[1]))
  }
  return scenarios.length ? scenarios : bullets
}

/** Words, counting each CJK character as one. */
export function wordCount(body) {
  return ((body || '').match(/[㐀-鿿]|[A-Za-z0-9_'-]+/g) || []).length
}

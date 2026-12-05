import { lineDiff } from './lineDiff'

const HEADING = /^#{1,6}\s+/
const ATTRIBUTION = /^决定 `/
const ACCEPTANCE = /^#{1,6}\s*(验收|acceptance)/i

const clean = line => line.replace(HEADING, '').replace(/^[-*+]\s+/, '').trim()

function additions(rows, decisions) {
  const items = []
  let item = null
  for (const row of rows) {
    const text = row.text.trim()
    if (row.type !== 'add') { item = null; continue }
    if (!text || ATTRIBUTION.test(text)) continue
    if (item && !HEADING.test(text)) { item.detail.push(clean(text)); continue }
    item = { title: clean(text), detail: [], decision: decisions.find(row => clean(text) === row.statement) || null }
    items.push(item)
  }
  return items.filter((entry, index) => entry.detail.length || entry.decision || !items[index + 1]?.decision)
}

function acceptance(body) {
  const lines = body.split('\n')
  const start = lines.findIndex(line => ACCEPTANCE.test(line))
  if (start < 0) return []
  const level = lines[start].match(/^#+/)[0].length
  const end = lines.findIndex((line, index) => index > start && new RegExp(`^#{1,${level}}\\s`).test(line))
  return lines.slice(start + 1, end < 0 ? undefined : end).map(line => line.trim())
    .filter(line => /^(Scenario:|[-*+]\s|\d+\.\s)/.test(line))
    .map(line => line.replace(/^Scenario:\s*/, '').replace(/^[-*+]\s+/, '').replace(/^\d+\.\s+/, ''))
}

// Reading a change as "kept / added / removed" is a view of the two bodies, so
// it is derived here on every edit and never stored beside the draft.
export function specChange(before, after, decisions = []) {
  const rows = lineDiff(before, after)
  const kept = rows.filter(row => row.type === 'context' && row.text.trim())
  const known = new Set(acceptance(before))
  const conditions = acceptance(after).map((text, index) => ({
    id: `AC-${String(index + 1).padStart(2, '0')}`, text, added: !known.has(text),
  }))
  return {
    kept: kept.length,
    sample: clean(kept.find(row => !HEADING.test(row.text) && !row.text.startsWith('```'))?.text || ''),
    added: additions(rows, decisions),
    removed: rows.filter(row => row.type === 'remove' && row.text.trim()).map(row => clean(row.text)),
    conditions,
  }
}

export const decisionLabel = (decisions, id) => `D-${String(decisions.findIndex(row => row.id === id) + 1).padStart(2, '0')}`

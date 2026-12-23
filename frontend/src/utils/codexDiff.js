import { diffWordsWithSpace } from 'diff'

export const diffModes = ['unified', 'inline', 'split']

export function diffRows(diff) {
  const lines = diff.split('\n')
  if (lines.at(-1) === '') lines.pop()
  const rows = []
  let removed = []
  let added = []
  function flush() {
    for (let i = 0; i < Math.max(removed.length, added.length); i++) {
      rows.push({ before: removed[i], after: added[i] })
    }
    removed = []
    added = []
  }
  for (const line of lines) {
    if (line.startsWith('-')) {
      if (added.length) flush()
      removed.push({ text: line.slice(1) })
    } else if (line.startsWith('+')) {
      added.push({ text: line.slice(1) })
    } else if (line.startsWith('\\') && (added.length || removed.length)) {
      const last = added.at(-1) ?? removed.at(-1)
      last.note = line
    } else {
      flush()
      if (line.startsWith(' ')) rows.push({ context: line.slice(1) })
      else rows.push({ meta: line })
    }
  }
  flush()
  return rows
}

export function inlineParts({ before, after }) {
  if (!before) return [{ added: true, value: after.text }]
  if (!after) return [{ removed: true, value: before.text }]
  // 限制整行替换时的搜索成本，超出预算仍保留两侧全文。
  return diffWordsWithSpace(before.text, after.text, { maxEditLength: 256 }) ?? [
    { removed: true, value: before.text }, { added: true, value: after.text },
  ]
}

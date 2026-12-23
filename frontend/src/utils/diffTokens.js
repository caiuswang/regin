import { common, createLowlight } from 'lowlight'
import { inlineParts } from './codexDiff.js'

const highlighter = createLowlight(common)

export function tokens(text, language) {
  if (!text || !language || !highlighter.registered(language)) return [{ text }]
  const result = []
  function collect(node, classes) {
    if (node.type === 'text') result.push({ text: node.value, classes })
    else for (const child of node.children) collect(child, node.properties?.className ?? classes)
  }
  try {
    collect(highlighter.highlight(language, text))
    return result
  } catch {
    return [{ text }]
  }
}

// 先对整行着色，再按词级差异切分。否则字符串中的修改片段会丢失引号和语法上下文。
function tokenReader(line, language) {
  const parts = tokens(line?.text ?? '', language)
  let index = 0
  let offset = 0
  return length => {
    const result = []
    while (length > 0 && index < parts.length) {
      const part = parts[index]
      const text = part.text.slice(offset, offset + length)
      result.push({ text, classes: part.classes })
      length -= text.length
      offset += text.length
      if (offset === part.text.length) {
        offset = 0
        index++
      }
    }
    return result
  }
}

export function inlineTokens(row, language) {
  const before = tokenReader(row.before, language)
  const after = tokenReader(row.after, language)
  return inlineParts(row).map(({ added, removed, value }) => {
    const old = !added && before(value.length)
    return { added, removed, tokens: removed ? old : after(value.length) }
  })
}

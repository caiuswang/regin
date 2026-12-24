import { formatter } from '../i18n/active.js'

export function isCodexPatch(span) {
  return span.name === 'tool.apply_patch'
    || (span.name === 'tool.failure' && span.attributes?.tool_name === 'apply_patch')
}

function recordedFiles({ file_changes, paths, file_path, tool_input }) {
  if (Array.isArray(file_changes) && file_changes.length) return file_changes
  const known = [file_path, tool_input?.file_path, ...(Array.isArray(paths) ? paths : []),
    ...(Array.isArray(tool_input?.paths) ? tool_input.paths : [])]
  return [...new Set(known.filter(Boolean))].map(path => ({ path, op: 'unknown' }))
}

function isFileReceipt(text, changes) {
  const lines = text.replace(/\r\n/g, '\n').trimEnd()
    .replace(/^Exit code: 0\nWall time: [\d.]+ seconds\nOutput:\n/, '').split('\n')
  if (lines.shift() !== 'Success. Updated the following files:' || !changes.length) return false
  const codes = { add: 'A', update: 'M', delete: 'D', move: 'M' }
  const expected = changes.map(file => `${codes[file.op]} ${file.to || file.path}`).sort()
  lines.sort()
  return lines.length === expected.length && expected.every((entry, index) => entry === lines[index])
}

export function codexPatch(span) {
  const a = span.attributes || {}
  const status = a.status || ({ OK: 'completed', ERROR: 'failed', PENDING: 'inProgress' }[span.status_code] || 'unknown')
  const failed = span.name === 'tool.failure' || span.status_code === 'ERROR' || status === 'failed'
  const t = (key) => formatter().t(key)
  const operations = {
    add: () => t('sessions.codex_patch.add'),
    update: () => t('sessions.codex_patch.update'),
    delete: () => t('sessions.codex_patch.delete'),
    move: () => t('sessions.codex_patch.move'),
  }
  const statusLabel = failed && !['declined', 'interrupted'].includes(status)
    ? t('sessions.codex_patch.failed') : t('sessions.codex_command.' + status)
  const lines = [span.status_message, a.error, a.output].filter(value => typeof value === 'string' && value)
  const changes = recordedFiles(a)
  const diagnostics = [...new Set(lines)].filter(line => !lines.some(other => other !== line && other.includes(line)))
    .filter(line => failed || status !== 'completed' || !isFileReceipt(line, changes))
  const files = changes.map(file => ({
    path: file.path,
    to: file.to,
    op: Object.hasOwn(operations, file.op) ? operations[file.op]() : t('sessions.codex_patch.unknown'),
    diff: status === 'completed' && !failed ? file.diff : '',
  }))
  const aggregateDiff = status === 'completed' && !failed && !files.some(file => file.diff) ? a.diff : ''
  return { files, diagnostics, failed, statusLabel, aggregateDiff, unavailable: t('sessions.codex_patch.unavailable') }
}

export function patchCopyText(patch) {
  return [
    patch.statusLabel, ...patch.diagnostics,
    ...patch.files.map(file => [
      [file.op, file.path, file.to && '→ ' + file.to].filter(Boolean).join(' '),
      file.diff || (!patch.aggregateDiff && patch.unavailable),
    ].filter(Boolean).join('\n')),
    patch.aggregateDiff || (!patch.files.length && patch.unavailable),
  ].filter(Boolean).join('\n\n')
}

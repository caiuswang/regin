// A file is addressed by its source's query parameters, the same ones
// /api/files/* takes and the /files URL carries (I8): `project=&path=[&rev=]`,
// `session=&path=[&rev=]` or `session=&span=`. Keeping one shape for the URL,
// the API and the viewer is what lets a later tree only rewrite the URL.
const SOURCE_KEYS = ['project', 'session', 'span', 'path', 'rev']

export function sourceFromQuery(query) {
  const source = {}
  for (const key of SOURCE_KEYS) {
    const value = query?.[key]
    const one = Array.isArray(value) ? value[0] : value
    if (one != null && one !== '') source[key] = String(one)
  }
  if (!source.project && !source.session) return null
  return source
}

export function sourceQueryString(source, extra = {}) {
  const params = new URLSearchParams()
  for (const key of SOURCE_KEYS) {
    if (source?.[key] != null && source[key] !== '') params.set(key, source[key])
  }
  for (const [key, value] of Object.entries(extra)) params.set(key, value)
  return params.toString()
}

// The viewer's own state beside the source (I8): `view=source|diff` (absent
// means the kind's default view) and `layout=inline` for the diff editor.
const VIEWS = new Set(['source', 'diff'])

export function viewFromQuery(query) {
  const one = (v) => (Array.isArray(v) ? v[0] : v)
  const view = VIEWS.has(one(query?.view)) ? one(query.view) : ''
  return {
    view,
    layout: view === 'diff' && one(query?.layout) === 'inline' ? 'inline' : '',
  }
}

export function filesPageHref(source, state = {}, anchor = '') {
  const extra = {}
  if (state.view) extra.view = state.view
  if (state.view === 'diff' && state.layout) extra.layout = state.layout
  return `/files?${sourceQueryString(source, extra)}${anchor || ''}`
}

export function rawUrl(source, extra) {
  return `/files/raw?${sourceQueryString(source, extra)}`
}

export function metaUrl(source) {
  return `/files/meta?${sourceQueryString(source)}`
}

// `#L10` or `#L10-L20` (GitHub's form; `#L10-20` is accepted too).
export function parseLineAnchor(hash) {
  const m = /^#?L(\d+)(?:-L?(\d+))?$/.exec(hash || '')
  if (!m) return null
  const a = Number(m[1])
  const b = m[2] ? Number(m[2]) : a
  if (a < 1 || b < 1) return null
  return { start: Math.min(a, b), end: Math.max(a, b) }
}

const LOCAL_SCHEME = /^([a-z][a-z0-9+.-]*:|\/\/)/i
const LINE_SUFFIX = /:(\d+)(?:-(\d+))?$/

function decodeOnce(value) {
  try { return decodeURIComponent(value) } catch { return value }
}

function normalizeAbsolutePath(path) {
  const parts = []
  for (const part of path.split('/')) {
    if (!part || part === '.') continue
    if (part === '..') {
      if (!parts.length) return null
      parts.pop()
    } else parts.push(part)
  }
  return `/${parts.join('/')}`
}

function fileUriPath(ref) {
  const match = /^file:\/\/([^/]*)(\/.*)?$/i.exec(ref)
  if (!match || (match[1] && match[1].toLowerCase() !== 'localhost')) return null
  return decodeOnce(match[2] || '/')
}

function lineReference(path, anchor) {
  const line = LINE_SUFFIX.exec(path)
  if (!line) return { path, anchor }
  return {
    path: path.slice(0, line.index),
    anchor: anchor || `#L${line[1]}${line[2] ? `-L${line[2]}` : ''}`,
  }
}

function splitLocalReference(ref) {
  const hashAt = ref.indexOf('#')
  const fragment = hashAt >= 0 ? ref.slice(hashAt) : ''
  let path = hashAt >= 0 ? ref.slice(0, hashAt) : ref
  path = path.split('?')[0]
  const line = LINE_SUFFIX.exec(path)
  const suffix = line ? `#L${line[1]}${line[2] ? `-L${line[2]}` : ''}` : ''
  if (line) path = path.slice(0, line.index)
  return { path: decodeOnce(path), anchor: parseLineAnchor(fragment) ? fragment : suffix }
}

/** Resolve a local Markdown file/image reference against one trace's cwd. */
export function resolveSessionReference(ref, traceId, cwd, explicit = false) {
  const raw = String(ref || '')
  if (!raw || !traceId) return null
  if (raw.startsWith('#')) return null
  if (/^https?:/i.test(raw)) return { kind: 'external', href: raw }
  if (LOCAL_SCHEME.test(raw)) {
    if (!/^file:/i.test(raw)) return { kind: 'refused' }
    const uriPath = fileUriPath(raw.split('#')[0].split('?')[0])
    if (!uriPath) return { kind: 'refused' }
    const { anchor } = splitLocalReference(raw)
    const target = lineReference(uriPath, anchor)
    const path = explicit ? target.path : normalizeAbsolutePath(target.path)
    return path ? { kind: 'local', source: { session: traceId, path }, anchor: target.anchor } : { kind: 'refused' }
  }
  const { path: target, anchor } = splitLocalReference(raw)
  if (explicit && target) return { kind: 'local', source: { session: traceId, path: target }, anchor }
  const base = String(cwd || '')
  if (!target || !base.startsWith('/')) return { kind: 'unavailable', anchor }
  const path = normalizeAbsolutePath(target.startsWith('/') ? target : `${base}/${target}`)
  return path ? { kind: 'local', source: { session: traceId, path }, anchor } : { kind: 'refused' }
}

export function formatBytes(n) {
  if (!Number.isFinite(n)) return ''
  if (n < 1024) return `${n} B`
  const units = ['KiB', 'MiB', 'GiB', 'TiB']
  let v = n / 1024
  let i = 0
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i++ }
  return `${v.toFixed(v < 10 ? 1 : 0)} ${units[i]}`
}

// A span names the trace that stored it, which is not always the trace the
// feed belongs to (a subagent's rows are served under its own scope), and the
// server looks a span up by that stored trace.
export function spanPathSource(span) {
  return sessionPathSource(span?.trace_id, span?.attributes?.file_path)
}

export function sessionPathSource(traceId, path) {
  return traceId && typeof path === 'string' && path
    ? { session: traceId, path }
    : null
}

export function hasImageOutput(toolOutput) {
  return Array.isArray(toolOutput) && toolOutput.some(block => block?.type === 'image')
}

// A hook row marks an image Read with `image_dimensions` alone, the one attribute
// of these the structural map keeps; the server finds the bytes.
export function isImageRead(span) {
  const a = span?.attributes
  return span?.name === 'tool.Read' && (hasImageOutput(a?.tool_output) || !!a?.image_dimensions)
}

function spanSource(span) {
  return span?.trace_id && span.span_id
    ? { session: span.trace_id, span: span.span_id }
    : null
}

export function readImageSource(span) {
  return isImageRead(span) ? spanSource(span) : null
}

// Only a Read that captured what it returned: most record nothing, and the span
// source then has nothing to serve but a 404 the viewer reads as "this file does
// not exist". The structural map strips `content` too, so a text Read whose body
// has not loaded yet offers nothing rather than a wrong answer.
export function readSpanSource(span) {
  const captured = span?.name === 'tool.Read' && typeof span.attributes?.content === 'string'
  return captured || isImageRead(span) ? spanSource(span) : null
}

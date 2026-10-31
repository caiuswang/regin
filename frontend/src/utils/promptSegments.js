// Reading a prompt-preview response (`segments` + `catalog`) as blocks.

export const LAUNCH_SURFACE = 'task-run-launch'

const surfaceKey = (surface, leaf) =>
  `pipeline.prompt_segments.surface.${String(surface).replaceAll('-', '_')}.${leaf}`

// Whitespace a call site glued between two blocks belongs to the block before
// it — on its own it would be a heading over nothing.
export function groupSegments(segments) {
  const groups = []
  for (const seg of segments) {
    const last = groups[groups.length - 1]
    if (last && (last.surface === seg.surface || !seg.text.trim())) {
      last.segments.push(seg)
    } else {
      groups.push({ key: `${groups.length}:${seg.surface}`, surface: seg.surface, segments: [seg] })
    }
  }
  return groups
}

// The blocks a run appends around the operator's own text, in prompt order.
export function attachedSurfaces(segments) {
  const seen = []
  for (const seg of segments) {
    if (seg.surface && seg.surface !== LAUNCH_SURFACE && !seen.includes(seg.surface)) {
      seen.push(seg.surface)
    }
  }
  return seen
}

export function surfaceLabel(surface, catalog, { t, te }) {
  const key = surfaceKey(surface, 'label')
  if (te(key)) return t(key)
  return catalog?.[surface]?.label || surface || ''
}

export function surfaceDescription(surface, catalog, { t, te }) {
  const key = surfaceKey(surface, 'desc')
  if (te(key)) return t(key)
  return catalog?.[surface]?.description || ''
}

export function variableDescription(seg, catalog, locale) {
  const descriptions = catalog?.[seg.surface]?.variables?.[seg.variable] || {}
  return descriptions[locale] || descriptions.en || ''
}

// What the composer's draft would be filed with, in the shape
// `POST /api/tasks/prompt-preview` takes — the same rules `create` applies.
export function draftPreviewPayload(draft, withBody) {
  const body = { kind: 'task' }
  if (draft.project_id) body.project_id = Number(draft.project_id)
  if (draft.feature_id) body.feature_id = Number(draft.feature_id)
  if (draft.feature_id && draft.kind && draft.kind !== 'task') body.kind = draft.kind
  if (withBody) body.body = draft.body || ''
  return body
}

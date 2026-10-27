// `next_step` is computed server-side with an English `label`; the client
// words it by `kind` (+ `params.variant` where one kind has two wordings)
// from `params`. The server's label is shown as is when the locale lacks the
// key — deliberately not the `en` fallback, so an unknown kind never renders
// text the server did not send — and when the step carries no `params` to
// fill the message with (a payload from before `params` existed).
const COUNTED = new Set(['slice', 'arm_slices', 'resolve_defects', 'reopen'])

export function nextStepKey(step) {
  const variant = step?.params?.variant
  return `pipeline.next_step.${step.kind}${variant ? `_${variant}` : ''}`
}

export function nextStepLabel(composer, step) {
  if (!step) return ''
  const params = step.params
  if (!params) return step.label
  const key = nextStepKey(step)
  if (!composer.te(key)) return step.label
  if (params.variant === 'refused') return composer.t(key, params)
  if (COUNTED.has(step.kind) && !params.variant) {
    return typeof params.count === 'number' ? composer.t(key, params, params.count) : step.label
  }
  return composer.t(key, params)
}

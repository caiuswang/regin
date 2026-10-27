// `next_step` is computed server-side with an English `label`; the client
// words it by `kind` (+ `params.variant` where one kind has two wordings)
// from `params`. A locale that lacks the key shows the server's label as is —
// deliberately not the `en` fallback, so an unknown kind never renders text
// the server did not send.
export function nextStepKey(step) {
  const variant = step?.params?.variant
  return `pipeline.next_step.${step.kind}${variant ? `_${variant}` : ''}`
}

export function nextStepLabel(composer, step) {
  if (!step) return ''
  const key = nextStepKey(step)
  if (!composer.te(key)) return step.label
  const params = step.params || {}
  return typeof params.count === 'number'
    ? composer.t(key, params, params.count)
    : composer.t(key, params)
}

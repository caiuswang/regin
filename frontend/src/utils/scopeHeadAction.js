import { DEFECTS_ANCHOR, SLICES_ANCHOR as SLICES } from './featureLinks.js'
import { nextStepLabel } from './nextStep.js'

//: The query flag that asks the feature page's Slices card to open its arm
//: sheet on arrival — the head cannot open a sheet that lives on another page.
export const ARM_SHEET_QUERY = 'arm'

// F155 R1: what the scoped Tasks head's primary button says and does, per
// `next_step.kind`. `to` is a route; `runTaskId` asks for `POST /run` on that
// task instead. `null` means no primary button at all. `i18n` is a composer
// (`useI18n()`): the kinds that echo the step's own label word it by kind.
const RULES = {
  write_spec: (id, _s, i18n) => ({ label: i18n.t('pipeline.scope_head.write_spec'), to: { path: `/features/${id}`, hash: '#feature-spec' } }),
  slice: (id, s, i18n) => ({ label: nextStepLabel(i18n, s), to: { path: `/features/${id}`, hash: `#${SLICES}` } }),
  arm_slices: (id, s, i18n) => ({
    label: nextStepLabel(i18n, s),
    to: { path: `/features/${id}`, query: { [ARM_SHEET_QUERY]: '1' }, hash: `#${SLICES}` },
  }),
  run: (_id, s, i18n) => {
    const m = /^\/tasks\/(\d+)$/.exec(s.target || '')
    const label = i18n.t('pipeline.scope_head.run')
    return m ? { label, runTaskId: Number(m[1]) } : { label, to: s.target }
  },
  watch: (_id, s, i18n) => ({ label: i18n.t('pipeline.scope_head.watch'), to: s.target }),
  resolve_defects: (id, s, i18n) => ({ label: nextStepLabel(i18n, s), to: { path: `/features/${id}`, hash: `#${DEFECTS_ANCHOR}` } }),
  ship: (id, _s, i18n) => ({ label: i18n.t('pipeline.scope_head.ship'), to: `/features/${id}` }),
  reopen: (id, s, i18n) => ({ label: nextStepLabel(i18n, s), to: `/features/${id}` }),
}

export function scopeHeadAction(featureId, step, i18n) {
  const rule = step && RULES[step.kind]
  return rule ? rule(featureId, step, i18n) : null
}

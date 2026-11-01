// An attempt's params read as the answers an operator looks for, shared by the
// task's parameters card and each row of its run history.

export function skillLabel(params) {
  const s = params?.skill
  if (!s?.name) return ''
  const also = s.also?.length ? ` +${s.also.length}` : ''
  return `/${s.name}${s.args ? ` ${s.args}` : ''}${also}`
}

export function agentLabel(params, fallback = '') {
  const { provider, model } = params || {}
  return [provider, model].filter(Boolean).join(' · ') || fallback
}

export function branchLabel(params) {
  const wt = params?.worktree
  if (!wt?.branch) return ''
  return wt.base ? `${wt.branch} ← ${wt.base}` : wt.branch
}

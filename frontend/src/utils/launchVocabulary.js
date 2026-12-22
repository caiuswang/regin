// One provider row of `/agent-runs/launch-options` (a `LaunchCapabilities`)
// read the way the server validates it (F206 R5), so a sheet never offers a
// value the launch route then refuses. Pure: no Vue, no i18n.

// No row means a server that serves no capabilities: every field is offered.
export function declares(row, field, mode = 'sdk') {
  return !row || (row.fields?.[mode] || []).includes(field)
}

export function modelIds(row) {
  return (row?.models || []).map(m => m.id)
}

// '' is "the provider's default", so the entry the run would get is the
// default model's.
export function modelEntry(row, model) {
  const id = model || row?.default_model || ''
  return (row?.models || []).find(m => m.id === id) || null
}

export function effortUnion(row) {
  const out = []
  for (const m of row?.models || []) {
    for (const e of m.efforts || []) if (!out.includes(e)) out.push(e)
  }
  return out
}

// A listed model is held to its own set; a custom or unknown one to the union.
export function effortChoices(row, model) {
  const entry = modelEntry(row, model)
  return entry ? [...(entry.efforts || [])] : effortUnion(row)
}

export const TURN_OPTION_FIELDS = ['service_tier', 'reasoning_summary']

export function turnOptionValues(row, field, mode = 'sdk') {
  return declares(row, field, mode) ? row?.turn_options?.[field] || [] : []
}

export function turnOptionLabel(t, field, value) {
  const key = `sessions.session_config.values.${field}.${value}`
  return TURN_OPTION_FIELDS.includes(field) ? t(key, value) : value
}

export function turnOptionChoices(t, values, field) {
  return [
    { value: '', label: t('pipeline.use_task_arm.use_server_setting') },
    ...values.map(value => ({ value, label: turnOptionLabel(t, field, value) })),
  ]
}

export function permissionChoices(row) {
  return [...(row?.permission_modes || [])]
}

// Whether the effort control is shown: declared for this launch mode and at
// least one value to pick for the chosen model.
export function showsEffort(row, model, mode = 'sdk') {
  if (!row) return true
  return declares(row, 'effort', mode) && effortChoices(row, model).length > 0
}

// I6: after a provider, model or launch-mode change, clear any value the new
// choice does not declare instead of sending it.
export function settleVocabulary(row, { model, effort, permission_mode, mode = 'sdk' }) {
  if (!row) return { effort, permission_mode }
  const keepEffort = effort && showsEffort(row, model, mode)
    && effortChoices(row, model).includes(effort)
  const keepMode = permission_mode && declares(row, 'permission_mode', mode)
    && permissionChoices(row).includes(permission_mode)
  return {
    effort: keepEffort ? effort : '',
    permission_mode: keepMode ? permission_mode : '',
  }
}

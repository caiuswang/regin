// The Tasks toolbar's chips: every filter off its default, as a removable
// "<field> <value> ×", and what removing it writes back into the URL.

import { formatter } from '../i18n/active.js'
import { STATUS_FILTERS, priorityChipLabel } from './taskMeta.js'

function statusLabel(key) {
  return STATUS_FILTERS.find(s => s.key === key)?.label || key
}

function userLabel(users, id) {
  return users.find(u => String(u.id) === String(id))?.name || `#${id}`
}

const TEXT_CHIPS = [
  { key: 'tag', fieldKey: 'pipeline.task_chips.field.tag' },
  { key: 'source', fieldKey: 'pipeline.task_chips.field.source' },
]

/**
 * `mode` is the Filter menu's: 'grouped' (next step, board), 'flat', or
 * 'graph' (grouped's axes plus "Open chains only"). A chip is only shown for an axis that reading honours — a status
 * chip over the board would name a filter the columns ignore.
 */
export function taskChips(state, { mode = 'grouped', mobile = false, users = [], feature = null } = {}) {
  const { t } = formatter()
  const chips = []
  if (mode === 'graph' && state.open !== '0') {
    chips.push({ key: 'open', field: t('pipeline.task_chips.field.show'),
                 value: t('pipeline.task_chips.open_chains_only'), patch: { open: '0' } })
  }
  if (state.priority) {
    chips.push({ key: 'priority', field: mobile ? '' : t('pipeline.task_chips.field.priority'),
                 value: priorityChipLabel(state.priority, { compact: mobile }),
                 patch: { priority: '' } })
  }
  if (mode === 'flat' && state.status) {
    chips.push({ key: 'status', field: t('pipeline.task_chips.field.status'), value: statusLabel(state.status),
                 patch: { status: '' } })
  }
  for (const { key, fieldKey } of TEXT_CHIPS) {
    if (state[key]) chips.push({ key, field: t(fieldKey), value: state[key], patch: { [key]: '' } })
  }
  if (state.feature_id) {
    const resolved = feature && String(feature.id) === String(state.feature_id)
    const value = resolved ? `#${state.feature_id} ${feature.title}` : `#${state.feature_id}`
    chips.push({ key: 'feature', field: t('pipeline.task_chips.field.feature'), value,
                 patch: { feature_id: '' } })
  }
  if (state.assignee) {
    chips.push({ key: 'assignee', field: t('pipeline.task_chips.field.assignee'), value: userLabel(users, state.assignee),
                 patch: { assignee: '' } })
  }
  // `feature_id` wins server-side (`query._by_grain`), so the chip would name
  // a filter the rows ignore.
  if (state.unfeatured === '1' && !state.feature_id) {
    chips.push({ key: 'unfeatured', field: t('pipeline.task_chips.field.show'),
                 value: t('pipeline.task_chips.no_feature_only'),
                 patch: { unfeatured: '' } })
  }
  if (mode === 'flat' && state.archived === '1') {
    chips.push({ key: 'archived', field: t('pipeline.task_chips.field.show'),
                 value: t('pipeline.task_chips.archived'), patch: { archived: '' } })
  }
  return chips
}

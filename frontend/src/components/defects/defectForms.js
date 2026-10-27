import api from '../../api'
import { formatter } from '../../i18n/active.js'

const t = (key, params) => formatter().t(key, params)

// The fields a defect verb collects before it posts. `invalid` is the same
// rule the server enforces, stated where the operator can still act on it.

const positive = (noun) => (raw) => (/^\d+$/.test(String(raw).trim()) && Number(raw) > 0
  ? '' : t(`misc.defect_forms.positive_id.${noun}`))

export const FORMS = {
  attribute: {
    invalid: raw => (raw ? '' : t('misc.defect_forms.attribute.invalid')),
    get hint() { return t('misc.defect_forms.attribute.hint') },
    send: (id, raw) => api.post(`/defects/${id}/attribute`, { feature_id: Number(raw) }),
    done: id => t('misc.defect_forms.attribute.done', { id }),
  },
  close: {
    get label() { return t('common.actions.close') },
    get placeholder() { return t('misc.defect_forms.close.placeholder') },
    invalid: raw => (raw.trim()
      ? '' : t('misc.defect_forms.close.invalid')),
    get hint() { return t('misc.defect_forms.close.hint') },
    send: (id, raw) => api.post(`/defects/${id}/close`, { missing_check: raw.trim() }),
    done: id => t('misc.defect_forms.close.done', { id }),
  },
  decline: {
    get label() { return t('misc.defect_forms.decline.label') },
    get placeholder() { return t('misc.defect_forms.decline.placeholder') },
    invalid: () => '',
    get hint() { return t('misc.defect_forms.decline.hint') },
    send: (id, raw) => api.post(`/defects/${id}/decline`, { reason: raw.trim() || null }),
    done: id => t('misc.defect_forms.decline.done', { id }),
  },
  merge: {
    invalid: positive('defect'),
    send: (id, raw) => api.post(`/defects/${id}/merge`, { into: Number(raw) }),
    done: id => t('misc.defect_forms.merge.done', { id }),
  },
  'fix-item': {
    get label() { return t('misc.defect_forms.fix_item.label') },
    get placeholder() { return t('misc.defect_forms.fix_item.placeholder') },
    invalid: positive('task'),
    get hint() { return t('misc.defect_forms.fix_item.hint') },
    send: (id, raw) => api.post(`/defects/${id}/fix-item`, { task_id: Number(raw.trim()) }),
    done: id => t('misc.defect_forms.fix_item.done', { id }),
  },
}

// A finished task cannot fix anything, so the picker offers only the ones
// still in play; any other id stays reachable by typing it.
const FINISHED = new Set(['done', 'archived'])
const LINKABLE_MAX = 200

export async function linkableTasks(featureId) {
  if (!featureId) return []
  const body = await api.get(`/tasks?feature_id=${featureId}&size=${LINKABLE_MAX}`)
  return (body.items || []).filter(t => !FINISHED.has(t.status))
}

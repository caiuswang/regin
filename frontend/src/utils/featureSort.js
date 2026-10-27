// `lib/features/index.py::SORT_KEYS` and `DEFAULT_SORT_KEY`. Restated rather
// than fetched because a select whose options arrive late renders a control
// with nothing in it; `tests/features/test_feature_sort_parity.py` holds the
// two lists equal.
import { formatter } from '../i18n/active.js'

// `label` is a getter so the select renders through the active locale.
function labelled(entry) {
  return Object.defineProperty(entry, 'label', {
    get() { return formatter().t(this.labelKey) },
    enumerable: true,
  })
}

export const FEATURE_SORT_OPTIONS = [
  { value: 'created:desc', labelKey: 'pipeline.feature_sort.created' },
  { value: 'activity:desc', labelKey: 'pipeline.feature_sort.activity' },
  { value: 'stage:asc', labelKey: 'pipeline.feature_sort.stage' },
  { value: 'rounds:desc', labelKey: 'pipeline.feature_sort.rounds' },
  { value: 'open_defects:desc', labelKey: 'pipeline.feature_sort.open_defects' },
  { value: 'escapes:desc', labelKey: 'pipeline.feature_sort.escapes' },
  { value: 'cost:desc', labelKey: 'pipeline.feature_sort.cost' },
].map(labelled)

export const DEFAULT_FEATURE_SORT = 'created:desc'

export const FEATURE_SORT_STORAGE_KEY = 'regin.features.sort'

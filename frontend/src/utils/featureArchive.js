// `lib/features/archive.py::ARCHIVE_FILTERS`, and the `hide` default every
// default list reads under.
import { formatter } from '../i18n/active.js'

export const ARCHIVE_DEFAULT = 'hide'

export const ARCHIVE_OPTIONS = ['hide', 'only', 'show'].map(value => Object.defineProperty(
  { value }, 'label', {
    get() { return formatter().t(`pipeline.feature_archive.filter.${value}`) },
    enumerable: true,
  }))

import { createI18n } from 'vue-i18n'
import { DEFAULT_LOCALE } from './locales.js'
import { datetimeFormats, numberFormatsByLocale } from './formats.js'

// Shared by the app (index.js) and the unit tests, so the tests exercise the
// same fallback/warning configuration the browser runs.
export function createReginI18n({ locale = DEFAULT_LOCALE, messages, dev = false } = {}) {
  return createI18n({
    legacy: false,
    globalInjection: true,
    locale,
    fallbackLocale: DEFAULT_LOCALE,
    messages,
    datetimeFormats,
    numberFormats: numberFormatsByLocale,
    missingWarn: dev,
    fallbackWarn: dev,
  })
}

// Server-sent chrome labels (settings fields) translate by stable key; when no
// locale has the key, the server's own text is shown. `te` on the fallback
// locale too, so a key only `en` carries still beats the raw server string.
export function translateOr(composer, key, fallback) {
  const has = composer.te(key) || composer.te(key, DEFAULT_LOCALE)
  return has ? composer.t(key) : fallback
}

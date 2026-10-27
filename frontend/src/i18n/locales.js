// Pure locale facts and the startup resolution rule — no Vue, no bundler
// globs, so `node --test` can import it directly.

export const SUPPORTED_LOCALES = Object.freeze(['en', 'zh-CN'])
export const DEFAULT_LOCALE = 'en'
export const STORAGE_KEY = 'regin_locale'

// Each language in its own name: a reader who cannot read the current UI
// language must still be able to find theirs.
export const LOCALE_NAMES = Object.freeze({
  en: 'English',
  'zh-CN': '简体中文',
})

export function isSupportedLocale(value) {
  return SUPPORTED_LOCALES.includes(value)
}

// Primary-subtag match, so zh-TW / zh-Hans / zh land on the one Chinese we ship.
function matchBrowserLanguage(tag) {
  if (typeof tag !== 'string' || !tag) return null
  const exact = SUPPORTED_LOCALES.find(l => l.toLowerCase() === tag.toLowerCase())
  if (exact) return exact
  const primary = tag.split('-')[0].toLowerCase()
  return SUPPORTED_LOCALES.find(l => l.split('-')[0].toLowerCase() === primary) || null
}

// stored (if valid) > first browser language that matches > DEFAULT_LOCALE.
// Only the FIRST browser language is consulted: a browser ordered
// ['fr', 'zh'] prefers French, and we have no French — that reads as "use the
// default", not "fall through to the user's second choice".
export function resolveLocale({ stored, languages } = {}) {
  if (isSupportedLocale(stored)) return stored
  const first = Array.isArray(languages) ? languages[0] : undefined
  return matchBrowserLanguage(first) || DEFAULT_LOCALE
}

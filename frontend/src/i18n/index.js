import { createReginI18n } from './instance.js'
import { bindFormatter } from './active.js'
import { DEFAULT_LOCALE, STORAGE_KEY, isSupportedLocale, resolveLocale } from './locales.js'

export { SUPPORTED_LOCALES, LOCALE_NAMES, STORAGE_KEY } from './locales.js'
export { translateOr } from './instance.js'

// `en` rides in the entry bundle as the fallback every other locale leans on;
// every other locale is a separate chunk fetched on first use.
const EN_FILES = import.meta.glob('../locales/en/*.json', { eager: true, import: 'default' })
const LAZY_FILES = import.meta.glob(['../locales/*/*.json', '!../locales/en/*.json'], { import: 'default' })

function areaOf(path) {
  return path.split('/').pop().replace(/\.json$/, '')
}

function localeOf(path) {
  const parts = path.split('/')
  return parts[parts.length - 2]
}

function assemble(entries) {
  return Object.fromEntries(entries.map(([path, value]) => [areaOf(path), value]))
}

export const i18n = createReginI18n({
  locale: DEFAULT_LOCALE,
  messages: { [DEFAULT_LOCALE]: assemble(Object.entries(EN_FILES)) },
  dev: import.meta.env.DEV,
})

bindFormatter(i18n.global)

export const locale = i18n.global.locale

const loaded = new Set([DEFAULT_LOCALE])

async function loadLocaleMessages(next) {
  if (loaded.has(next)) return
  const loaders = Object.entries(LAZY_FILES).filter(([path]) => localeOf(path) === next)
  if (!loaders.length) throw new Error(`no messages for locale ${next}`)
  const entries = await Promise.all(loaders.map(async ([path, load]) => [path, await load()]))
  i18n.global.setLocaleMessage(next, assemble(entries))
  loaded.add(next)
}

function activate(next) {
  locale.value = next
  document.documentElement.setAttribute('lang', next)
}

function readStored() {
  try { return localStorage.getItem(STORAGE_KEY) } catch { return null }
}

// The one write path for the locale (I4). Throws when the messages cannot be
// loaded, leaving the current locale untouched.
export async function setLocale(next) {
  if (!isSupportedLocale(next)) throw new Error(`unsupported locale ${next}`)
  await loadLocaleMessages(next)
  activate(next)
  // Storage can refuse (private mode, quota); the switch itself already took.
  try { localStorage.setItem(STORAGE_KEY, next) } catch { /* not persisted */ }
}

// Startup resolution. A browser-detected locale is applied but NOT stored: the
// user has not chosen it, so a later browser-language change is still followed.
export async function initLocale() {
  const resolved = resolveLocale({ stored: readStored(), languages: navigator.languages })
  try {
    await loadLocaleMessages(resolved)
    activate(resolved)
  } catch {
    activate(DEFAULT_LOCALE)
  }
}

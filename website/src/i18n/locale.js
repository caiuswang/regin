import { computed } from 'vue'
import { useRoute } from 'vue-router'
import { UI } from './ui.js'

export const LOCALES = ['en', 'zh-CN']
export const DEFAULT_LOCALE = 'en'
// The URL is the only source of the locale: English keeps every pre-F196 URL
// unprefixed, Chinese lives under /zh.
export const LOCALE_PREFIX = { en: '', 'zh-CN': '/zh' }
export const PREF_KEY = 'regin-site-locale'

const ZH = LOCALE_PREFIX['zh-CN']

export function splitLocale(path) {
  if (path === ZH || path.startsWith(`${ZH}/`)) return { locale: 'zh-CN', path: path.slice(ZH.length) || '/' }
  return { locale: DEFAULT_LOCALE, path }
}

// `to` is an unprefixed site path, optionally with a #hash; a bare #hash stays
// on the current page.
export function localePath(locale, to) {
  const prefix = LOCALE_PREFIX[locale]
  if (!prefix || !to.startsWith('/')) return to
  if (to === '/') return prefix
  if (to.startsWith('/#')) return `${prefix}${to.slice(1)}`
  return `${prefix}${to}`
}

// The preference only ever steers the first navigation onto an unprefixed
// URL; private mode and disabled storage throw, which reads as "no preference".
export function readPref() {
  try {
    const v = window.localStorage.getItem(PREF_KEY)
    return LOCALES.includes(v) ? v : null
  } catch {
    return null
  }
}

export function writePref(locale) {
  try {
    window.localStorage.setItem(PREF_KEY, locale)
  } catch {
    // Storage unavailable: the switch still navigates, it just isn't remembered.
  }
}

export function useLocale() {
  const route = useRoute()
  return computed(() => route.meta.locale ?? DEFAULT_LOCALE)
}

export function useLocalePath() {
  const locale = useLocale()
  return (to) => localePath(locale.value, to)
}

export function useUi() {
  const locale = useLocale()
  return computed(() => UI[locale.value])
}

export function fill(template, params) {
  return template.replace(/\{(\w+)\}/g, (_, k) => params[k] ?? '')
}

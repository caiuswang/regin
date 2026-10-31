// The per-locale versions of one prompt surface as the skeleton editor edits
// them. The base locale is the skeleton row itself; any other locale is
// fetched on first visit (`?locale=`), so a translation's body, its
// `body_source` and its localized variable descriptions come from the server.
import { computed, reactive, ref, watch } from 'vue'
import api from '../api'

export const BASE_PROMPT_LOCALE = 'en'

// Keyed to frontend/src/locales/ and lib/prompts/locale.py LOCALES. Labels
// are autonyms, so they are not translated.
export const PROMPT_LOCALES = [
  { value: 'en', label: 'English' },
  { value: 'zh-CN', label: '简体中文' },
]

export function promptLocaleLabel(id) {
  return PROMPT_LOCALES.find((l) => l.value === id)?.label || id
}

export function usePromptLocaleVersions(skeleton, initialLocale) {
  const locale = ref(PROMPT_LOCALES.some((l) => l.value === initialLocale)
    ? initialLocale : BASE_PROMPT_LOCALE)
  const fetched = reactive({})
  const drafts = reactive({})
  // The body each draft was seeded from: a draft still equal to it holds no
  // unsaved edit, so a refresh may replace it.
  const seeds = {}
  const inFlight = new Set()
  const loadError = ref('')

  function baseVersion() {
    const s = skeleton()
    return { body: s.body || '', body_source: 'stored', variables: s.variables || [] }
  }

  function seed(id, body, force) {
    if (force || !(id in drafts) || drafts[id] === seeds[id]) drafts[id] = body
    seeds[id] = body
  }

  async function fetchVersion(id, force = false) {
    if (inFlight.has(id)) return
    inFlight.add(id)
    const slug = skeleton().slug
    loadError.value = ''
    try {
      const res = await api.get(`/prompt-templates/${encodeURIComponent(slug)}?locale=${encodeURIComponent(id)}`)
      if (skeleton().slug !== slug) return
      fetched[id] = res.template
      seed(id, res.template.body || '', force)
    } catch (e) {
      loadError.value = e?.message || String(e)
    } finally {
      inFlight.delete(id)
    }
  }

  function ensure(id, force = false) {
    if (id === BASE_PROMPT_LOCALE) seed(id, baseVersion().body, force)
    else if (force || !fetched[id]) fetchVersion(id, force)
  }

  // The panel replaces the skeleton object after every save / reset. The
  // locale on screen is the one acted on, so it takes the server's body; any
  // other locale keeps an unsaved draft and refreshes only when clean.
  watch(skeleton, () => {
    for (const id of Object.keys(fetched)) delete fetched[id]
    if (locale.value !== BASE_PROMPT_LOCALE) seed(BASE_PROMPT_LOCALE, baseVersion().body, false)
    ensure(locale.value, true)
  })
  watch(locale, (id) => ensure(id), { immediate: true })

  const version = computed(() => (locale.value === BASE_PROMPT_LOCALE
    ? baseVersion() : fetched[locale.value] || null))
  const draft = computed({
    get: () => drafts[locale.value] ?? '',
    set: (value) => { drafts[locale.value] = value },
  })
  const bodyDirty = computed(() => !!version.value && draft.value !== (version.value.body || ''))

  return { locale, version, draft, bodyDirty, loadError }
}

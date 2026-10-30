import { computed, inject, onBeforeUnmount, provide, ref, watch } from 'vue'
import { DEFAULT_THEME, FALLBACK_THEME, THEMES, THEME_LIST, classicTheme, isThemeId } from '../pipeline/themes/registry'
import { formatter } from '../i18n/active.js'
import { useFlash } from './useFlash'

// The pipeline shell's theme: 'classic' | 'pixel' (registry.js). A viewer
// preference like light/dark, and orthogonal to it — `data-theme` stays owned
// by useTheme, this one owns `data-pl-theme`.
const THEME_KEY = 'regin_pipeline_theme'
const ATTRIBUTE = 'data-pl-theme'

function storedTheme() {
  const stored = localStorage.getItem(THEME_KEY)
  return isThemeId(stored) ? stored : DEFAULT_THEME
}

const preference = ref(storedTheme())
const loaded = new Map([[FALLBACK_THEME, classicTheme]])
// The theme actually rendering: the preference once its module is in, or
// classic when that module failed. A fallback never rewrites the preference.
const activeId = ref(null)
const status = ref('resolving')
// What `<html>` carries — null whenever no shell tab is mounted.
const applied = ref(null)
let request = 0

// Shared primitives that teleport (Select's listbox, DropdownMenu, Popover,
// Dialog) land in <body>, where `html[data-pl-theme]` reaches them wherever
// they were opened from. Injection follows the component tree instead of the
// DOM, so a primitive hooks itself only when the shell that owns it is themed.
const PL_SCOPE = Symbol('plScope')
const UNSCOPED = computed(() => false)

async function resolve(id) {
  const token = ++request
  if (loaded.has(id)) {
    activeId.value = id
    status.value = 'ready'
    return
  }
  status.value = 'resolving'
  try {
    const module = await THEMES[id].load()
    loaded.set(id, module)
    if (token !== request) return
    activeId.value = id
  } catch {
    if (token !== request) return
    activeId.value = FALLBACK_THEME
    const { t } = formatter()
    useFlash().flash(t('pipeline.pipeline_theme.load_failed', {
      theme: t(THEMES[id].labelKey), fallback: t(THEMES[FALLBACK_THEME].labelKey),
    }), 'error')
  }
  status.value = 'ready'
}

function apply(id) {
  applied.value = id
  if (id) document.documentElement.setAttribute(ATTRIBUTE, id)
  else document.documentElement.removeAttribute(ATTRIBUTE)
}

export function usePipelineTheme() {
  function setPreference(next) {
    if (!isThemeId(next) || (next === preference.value && next === activeId.value)) return
    preference.value = next
    localStorage.setItem(THEME_KEY, next)
    resolve(next)
  }

  return {
    themes: THEME_LIST,
    preference,
    activeId,
    ready: computed(() => status.value === 'ready'),
    setPreference,
  }
}

// The shell's half: resolve the stored preference on mount, and mirror the
// active theme onto <html> only while `onTab()` holds. The previous theme
// stays applied while the next one loads, so the header never goes bare. On <html>, not the
// shell, because the create dialogs, the picker and toasts teleport to <body>.
export function useShellTheme(onTab) {
  if (activeId.value !== preference.value) resolve(preference.value)
  watch(
    () => (onTab() ? activeId.value : null),
    apply,
    { immediate: true },
  )
  onBeforeUnmount(() => apply(null))
  provide(PL_SCOPE, computed(() => applied.value != null))
}

export function usePlScope() {
  return inject(PL_SCOPE, UNSCOPED)
}

// For a surface mounted beside the shell rather than under it (the app-wide
// confirm): themed exactly while a shell tab is, since only a shell tab can
// have opened it then.
export function useAppliedPlScope() {
  return computed(() => applied.value != null)
}

// The module slots and glyphs resolve against: classic wherever the shell
// has not applied a theme — detail pages, and everything outside the shell.
export function useAppliedTheme() {
  return computed(() => (applied.value && loaded.get(applied.value)) || classicTheme)
}

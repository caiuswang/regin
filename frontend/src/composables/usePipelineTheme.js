import { computed, inject, onBeforeUnmount, provide, ref, watch } from 'vue'
import { DEFAULT_THEME, FALLBACK_THEME, THEMES, THEME_LIST, classicTheme, isExtensionThemeId, isThemeId } from '../pipeline/themes/registry'
import { activateThemeSheet, extensionThemes, loadExtensionTheme, useExtensionLoader } from '../workbench/runtime.js'
import { formatter } from '../i18n/active.js'
import { useFlash } from './useFlash'
import { useWorkbenchTheme } from './useWorkbenchLayout.js'

// The pipeline shell's theme: 'classic' | 'pixel' (registry.js). A viewer
// preference like light/dark, and orthogonal to it — `data-theme` stays owned
// by useTheme, this one owns `data-pl-theme`. A project's layout may name a
// default, which a viewer's explicit pick outranks (R4).
const THEME_KEY = 'regin_pipeline_theme'
const ATTRIBUTE = 'data-pl-theme'

const isPickable = value => isThemeId(value) || isExtensionThemeId(value)

function storedTheme() {
  const stored = localStorage.getItem(THEME_KEY)
  return isPickable(stored) ? stored : null
}

/** R4: the viewer's explicit pick, else the project's, else the default.
 * `projectTheme` undefined means the layout has not answered yet → undefined. */
export function wantedTheme(preference, projectTheme) {
  if (preference) return preference
  if (projectTheme === undefined) return undefined
  return projectTheme || DEFAULT_THEME
}

// The project whose extension themes the shell offers (null: none / all).
const themeProject = ref(null)

const themeLabel = (t, id) => (THEMES[id] ? t(THEMES[id].labelKey)
  : extensionThemes(themeProject.value).find(e => e.id === id)?.label || id)

/** A picker entry's label: a bundled theme's i18n key, else an extension
 * theme's literal manifest label. */
export const choiceLabel = (t, entry) => (entry.labelKey ? t(entry.labelKey) : entry.label)

/** The themes a picker for `project` offers: the bundled ones, then every
 * extension theme rendering there (R2). */
export function themeChoices(project = null) {
  return [...THEME_LIST, ...extensionThemes(project)]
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

// An extension theme is a stylesheet over classic's slots. It is re-checked on
// every resolve, since whether it renders depends on the project (R1).
async function loadTheme(id) {
  if (THEMES[id]) return THEMES[id].load()
  if (!isExtensionThemeId(id)) throw new Error(`unknown theme ${id}`)
  await loadExtensionTheme(id, themeProject.value)
  return classicTheme
}

async function resolve(id) {
  const token = ++request
  if (loaded.has(id) && THEMES[id]) {
    activeId.value = id
    status.value = 'ready'
    return
  }
  status.value = 'resolving'
  try {
    const module = await loadTheme(id)
    loaded.set(id, module)
    if (token !== request) return
    activeId.value = id
  } catch {
    if (token !== request) return
    activeId.value = FALLBACK_THEME
    const { t } = formatter()
    useFlash().flash(t('pipeline.pipeline_theme.load_failed', {
      theme: themeLabel(t, id), fallback: themeLabel(t, FALLBACK_THEME),
    }), 'error')
  }
  status.value = 'ready'
}

function apply(id) {
  applied.value = id
  activateThemeSheet(id)
  if (id) document.documentElement.setAttribute(ATTRIBUTE, id)
  else document.documentElement.removeAttribute(ATTRIBUTE)
}

export function usePipelineTheme() {
  function setPreference(next) {
    if (!isPickable(next) || (next === preference.value && next === activeId.value)) return
    preference.value = next
    localStorage.setItem(THEME_KEY, next)
    // Re-picking the preference after its load failed changes nothing the
    // shell watches, so retry it here.
    if (next !== activeId.value) resolve(next)
  }

  return {
    themes: computed(() => themeChoices(themeProject.value)),
    preference,
    activeId,
    ready: computed(() => status.value === 'ready'),
    setPreference,
  }
}

// The shell's half: resolve the wanted theme for `project()` (a repo id, or
// null for the global layout), and mirror the active theme onto <html> only
// while `onTab()` holds. The previous theme stays applied while the next one
// loads, so the header never goes bare. On <html>, not the shell, because the
// create dialogs, the picker and toasts teleport to <body>.
export function useShellTheme(onTab, project = () => null) {
  const projectTheme = useWorkbenchTheme(project)
  useExtensionLoader(project)
  watch(() => /^\d+$/.test(String(project() ?? '')) ? Number(project()) : null,
    (p) => { themeProject.value = p }, { immediate: true })
  // An extension theme renders on some projects only, so a project change
  // re-resolves it even when the wanted id is the same.
  watch(() => [wantedTheme(preference.value, projectTheme.value), themeProject.value], ([id], old) => {
    const moved = old && old[1] !== themeProject.value && isExtensionThemeId(id)
    if (id !== undefined && (id !== activeId.value || moved)) resolve(id)
  }, { immediate: true })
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

// The pipeline shell's themes. A theme changes how the shell's tabs look and
// nothing about what they do, so a third one is a new folder plus a line here.
import classic from './classic/index.js'

export const DEFAULT_THEME = 'pixel'
// Bundled eagerly, so it is what renders when another theme's chunk fails.
export const FALLBACK_THEME = 'classic'

export const THEMES = {
  classic: { id: 'classic', label: 'Classic', labelKey: 'pipeline.pixel.theme.classic', load: () => Promise.resolve(classic) },
  pixel: { id: 'pixel', label: 'Pixel', labelKey: 'pipeline.pixel.theme.pixel', load: () => import('./pixel/index.js').then(m => m.default) },
}

export const THEME_LIST = Object.values(THEMES)

export function isThemeId(value) {
  return typeof value === 'string' && Object.hasOwn(THEMES, value)
}

// An extension's theme: `<extension-id>.<key>` (R2). Whether it is offered
// on a project is the server's answer, so the shape is all this checks.
const EXTENSION_THEME_RE = /^[a-z0-9][a-z0-9-]*\.[A-Za-z0-9][A-Za-z0-9._-]*$/

export function isExtensionThemeId(value) {
  return typeof value === 'string' && !value.startsWith('core.') && EXTENSION_THEME_RE.test(value)
}

export { classic as classicTheme }

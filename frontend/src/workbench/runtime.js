// The extension runtime (ExtensionContext v1): load each rendering
// extension's entry once per page, hand it a context, and collect the
// surfaces and commands it registers.
//
// The entry is fetched with the viewer's bearer token and imported from a
// blob URL — a bare `import()` of the API URL could not carry the header.
// `?safe=1` on the URL a page was opened with loads nothing for the life of
// that page; reloading without it is the way back.
import * as vue from 'vue'
import { onBeforeRouteLeave, onBeforeRouteUpdate } from 'vue-router'
import { computed, markRaw, reactive, readonly, toValue } from 'vue'
import api from '../api'
import Button from '../components/ui/Button.vue'
import Card from '../components/Card.vue'
import Icon from '../components/ui/Icon.vue'
import MarkdownContent from '../components/MarkdownContent.vue'
import Textarea from '../components/ui/Textarea.vue'
import Input from '../components/ui/Input.vue'
import { shellProjectId } from '../composables/usePipelineScope.js'
import { useProjects } from '../composables/useProjects.js'

export const API_VERSION = 1
export const SAFE_MODE = typeof window !== 'undefined'
  && new URLSearchParams(window.location.search).get('safe') === '1'

const MarkdownEditor = vue.defineAsyncComponent(() => import('../components/editor/MarkdownEditor.vue'))
const FeaturePicker = vue.defineAsyncComponent(() => import('../components/pipeline/FeaturePicker.vue'))
const FeatureSpec = vue.defineAsyncComponent(() => import('../components/features/FeatureSpec.vue'))
const UI = Object.freeze({ Button, Card, FeatureSpec, FeaturePicker, Icon, Input, MarkdownContent, MarkdownEditor, Textarea })

// extension id → { status: 'loading'|'ready'|'failed', error, row, surfaces, commands }
const loaded = reactive({})
// project key → Promise of its `/api/extensions?project=` listing
const listings = new Map()
// project key → { ids: Set of the extension ids that render there, error }
const rendering = reactive({})
// Bumped to make every loader re-read its project's listing.
const revision = vue.ref(0)

// A repo id, or null for "no single project" (the global scope, `all`).
const projectOf = p => (/^\d+$/.test(String(p ?? '')) ? Number(p) : null)
const keyOf = project => (projectOf(project) == null ? 'global' : String(projectOf(project)))

/** `notes.panel` → ['notes', 'panel']; null for a core id. */
export function splitId(id) {
  const dot = String(id).indexOf('.')
  if (dot < 1) return null
  const owner = id.slice(0, dot)
  return owner === 'core' ? null : [owner, id.slice(dot + 1)]
}

export const isCoreId = id => String(id).startsWith('core.')

const filePath = (row, rel) => `/extensions/${encodeURIComponent(row.id)}/files/${
  rel.split('/').map(encodeURIComponent).join('/')}`

// The project a page outside the pipeline shell (an `/x/` page) is about.
const pageProject = vue.ref(null)

/** Name the project the open extension page is about (null: none). */
export function setPageProject(project) {
  pageProject.value = projectOf(project)
}

// `ctx.project`: the pipeline shell's project, else the extension page's.
function contextProject() {
  const { items, ensure } = useProjects()
  ensure()
  return readonly(computed(() => {
    const id = shellProjectId() ?? pageProject.value
    return { id, name: items.value.find(p => p.id === id)?.name || '' }
  }))
}

async function mutate(method, path, body) {
  const out = await api[method](path, body)
  if (out?.ok === false) throw Object.assign(new Error(out.msg), { status: out.status })
  return out
}

function storageFor(extId, project) {
  const qs = () => (project.value.id == null ? '' : `?project=${project.value.id}`)
  const base = `/extensions/${encodeURIComponent(extId)}/data`
  return Object.freeze({
    get: async key => (await api.get(`${base}/${encodeURIComponent(key)}${qs()}`)).value,
    set: async (key, value) => { await mutate('put', `${base}/${encodeURIComponent(key)}${qs()}`, { value }) },
    list: async () => (await api.get(`${base}${qs()}`)).keys,
  })
}

const apiPath = path => (String(path).startsWith('/api/') ? String(path).slice(4) : String(path))

function declared(row, kind) {
  return new Map((row.contributes?.[kind] || []).map(c => [c.key, c]))
}

function makeContext(row, entry) {
  const project = contextProject()
  const surfaces = declared(row, 'surfaces')
  const commands = declared(row, 'commands')
  const register = Object.freeze({
    surface(key, component) {
      if (!surfaces.has(key)) {
        console.warn(`[extension ${row.id}] register.surface(${key}): not declared in the manifest; ignored`)
        return
      }
      entry.surfaces[key] = markRaw(component)
    },
    command(key, run) {
      if (!commands.has(key) || typeof run !== 'function') {
        console.warn(`[extension ${row.id}] register.command(${key}): not declared in the manifest; ignored`)
        return
      }
      entry.commands[key] = run
    },
  })
  return Object.freeze({
    apiVersion: API_VERSION,
    extensionId: row.id,
    onBeforeNavigate(guard) {
      onBeforeRouteLeave(guard)
      onBeforeRouteUpdate(guard)
    },
    vue,
    ui: UI,
    api: Object.freeze({
      get: path => api.get(apiPath(path)),
      post: (path, body) => mutate('post', apiPath(path), body),
    }),
    project,
    storage: storageFor(row.id, project),
    // A surface is handed its slot's project, which on a detail page can
    // differ from the shell's scope; this reads and writes that one.
    storageFor: p => storageFor(row.id, { value: { id: projectOf(p) } }),
    register,
  })
}

// Surfaces and commands an entry exports under the manifest's `export` name
// stand in for any it did not register by hand.
function adoptExports(row, entry, mod) {
  for (const [key, s] of declared(row, 'surfaces')) {
    if (!entry.surfaces[key] && mod[s.export]) entry.surfaces[key] = markRaw(mod[s.export])
  }
  for (const [key, c] of declared(row, 'commands')) {
    if (!entry.commands[key] && typeof mod[c.export] === 'function') entry.commands[key] = mod[c.export]
  }
}

async function importEntry(row) {
  const code = await api.getText(filePath(row, row.entry))
  const url = URL.createObjectURL(new Blob([code], { type: 'text/javascript' }))
  try {
    return await import(/* @vite-ignore */ url)
  } finally {
    URL.revokeObjectURL(url)
  }
}

async function activate(row) {
  const entry = loaded[row.id] = reactive({
    status: 'loading', error: '', row: markRaw(row), surfaces: {}, commands: {},
  })
  try {
    const mod = await importEntry(row)
    if (typeof mod.activate === 'function') await mod.activate(makeContext(row, entry))
    adoptExports(row, entry, mod)
    entry.status = 'ready'
  } catch (e) {
    entry.status = 'failed'
    entry.error = e?.message || String(e)
    entry.commands = {}
  }
}

function listing(project) {
  const key = keyOf(project)
  if (!listings.has(key)) {
    const qs = project == null ? '' : `?project=${encodeURIComponent(project)}`
    const request = api.get(`/extensions${qs}`)
      .then(body => body.extensions || [])
      .catch((e) => { listings.delete(key); throw e })
    listings.set(key, request)
  }
  return listings.get(key)
}

/** Load every extension that renders on `project` and is not loaded yet. */
export async function loadExtensions(raw = null) {
  if (SAFE_MODE) return
  const project = projectOf(raw)
  const key = keyOf(project)
  // An answer asked before the last forgetExtensionListings() is stale.
  const asked = revision.value
  let rows
  try {
    rows = await listing(project)
  } catch (e) {
    if (asked === revision.value) rendering[key] = { ids: new Set(), error: e?.message || String(e) }
    return
  }
  if (asked !== revision.value) return
  const shown = rows.filter(r => r.renders && r.state === 'trusted')
  await Promise.all(shown
    .filter(r => !loaded[r.id])
    .map(r => (r.entry ? activate(r) : (loaded[r.id] = reactive({
      status: 'ready', error: '', row: markRaw(r), surfaces: {}, commands: {},
    })))))
  rendering[key] = { ids: new Set(shown.map(r => r.id)), error: '' }
}

/** Keep the extensions that render on `project` (a getter/ref) loaded. */
export function useExtensionLoader(project = null) {
  vue.watch(() => [projectOf(toValue(project)), revision.value], ([p]) => loadExtensions(p), { immediate: true })
}

/** Re-read which extensions render, after one was trusted, enabled or
 * disabled. Code already imported stays imported until the page reloads,
 * but it renders, and its commands list, only where the new answer says. */
export function forgetExtensionListings() {
  listings.clear()
  revision.value += 1
}

/** Whether extension `extId` renders on `project`: true, false, or null
 * while unknown. */
function rendersOn(extId, project) {
  const known = rendering[keyOf(project)]
  return known ? known.ids.has(extId) : null
}

function surfaceState(extId, key, project) {
  const known = rendering[keyOf(project)]
  if (known?.error) return { status: 'failed', error: known.error, extId, title: key }
  const on = rendersOn(extId, project)
  if (on === false) return { status: 'absent', extId, title: key }
  const entry = loaded[extId]
  const declared = (entry?.row.contributes?.surfaces || []).find(s => s.key === key)
  const title = declared?.title || key
  if (on === null || !entry || entry.status === 'loading') return { status: 'loading', extId, title }
  if (entry.status === 'failed') return { status: 'failed', error: entry.error, extId, title }
  if (!declared) return { status: 'absent', extId, title }
  const component = entry.surfaces[key]
  if (!component) return { status: 'failed', error: `surface ${key} was not registered`, extId, title }
  return { status: 'ready', component, extId, title }
}

/**
 * useExtensionSurface — what contribution `id` (`<ext>.<key>`) renders as on
 * `project`: `{ status, error, component, title }`. `status` is 'loading'
 * until the entry settles, 'failed' when it did not, when it never provided
 * this surface or when the extensions could not be listed, 'absent' when
 * the extension does not render on `project` (R1) or declares no such
 * surface, and 'safe' under `?safe=1`.
 */
export function useExtensionSurface(id, project = null) {
  useExtensionLoader(project)
  return computed(() => {
    const parts = splitId(toValue(id))
    if (!parts) return { status: 'failed', error: `not an extension surface: ${toValue(id)}`, extId: '' }
    if (SAFE_MODE) return { status: 'safe', extId: parts[0], title: parts[1] }
    return surfaceState(parts[0], parts[1], toValue(project))
  })
}

/** The title an extension's manifest gives contribution `id`, or its key. */
export function extensionTitle(id) {
  const parts = splitId(id)
  if (!parts) return id
  const row = loaded[parts[0]]?.row
  return (row?.contributes?.surfaces || []).find(s => s.key === parts[1])?.title || parts[1]
}

/** Every command of an extension that renders on the open project (the
 * pipeline shell's, else the extension page's): `{ id, title, extension, run }`. */
export const extensionCommands = computed(() => {
  const project = shellProjectId() ?? pageProject.value
  return Object.values(loaded)
    .filter(e => e.status === 'ready' && rendersOn(e.row.id, project))
    .flatMap(e => (e.row.contributes?.commands || [])
      .filter(c => typeof e.commands[c.key] === 'function')
      .map(c => ({ id: `${e.row.id}.${c.key}`, title: c.title, extension: e.row.name || e.row.id, run: e.commands[c.key] })))
})

/** Every theme an extension that renders on `project` contributes:
 * `{ id: '<ext>.<key>', label }`. Empty until that project's listing is in. */
export function extensionThemes(project = null) {
  const known = rendering[keyOf(project)]
  if (SAFE_MODE || !known) return []
  return [...known.ids].flatMap(extId => (loaded[extId]?.row.contributes?.themes || [])
    .map(theme => ({ id: `${extId}.${theme.key}`, label: theme.label })))
}

// theme id → Promise of its stylesheet, injected once per page.
const themeSheets = new Map()

function injectSheet(id, row, css) {
  const sheet = api.getText(filePath(row, css)).then((text) => {
    const el = document.createElement('style')
    el.dataset.extTheme = id
    // The shell may have moved to another theme while this was in flight.
    el.disabled = document.documentElement.getAttribute('data-pl-theme') !== id
    el.textContent = text
    document.head.appendChild(el)
  })
  sheet.catch(() => themeSheets.delete(id))
  themeSheets.set(id, sheet)
  return sheet
}

/** Load extension theme `id` for `project`: rejects unless its extension
 * renders there (R4 then falls back to the bundled theme). */
export async function loadExtensionTheme(id, project = null) {
  if (SAFE_MODE) throw new Error('safe mode loads no extension theme')
  await loadExtensions(project)
  const parts = splitId(id)
  const theme = parts && rendersOn(parts[0], project)
    && (loaded[parts[0]]?.row.contributes?.themes || []).find(t => t.key === parts[1])
  if (!theme) throw new Error(`theme ${id} is not offered on this project`)
  await (themeSheets.get(id) || injectSheet(id, loaded[parts[0]].row, theme.css))
}

/** Switch every injected extension stylesheet off except `active`'s. */
export function activateThemeSheet(active) {
  document.querySelectorAll('style[data-ext-theme]').forEach((el) => {
    el.disabled = el.dataset.extTheme !== active
  })
}

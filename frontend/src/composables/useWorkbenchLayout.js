import { computed, ref, toValue, watch } from 'vue'
import api from '../api'
import { defaultSlot } from '../workbench/core.js'
import { SAFE_MODE, isCoreId } from '../workbench/runtime.js'

// One resolved layout per project (`null` = global), shared by every view that
// renders a slot, so the rail, the tab strip and the page under them read it
// once. A slot renders its core defaults until the server answers, and on a
// failed read keeps them: a layout is presentation, never a reason to blank a
// page.
const resolved = ref({})
const inflight = new Map()

const keyOf = project => (project == null ? 'global' : String(project))

async function fetchLayout(project) {
  const key = keyOf(project)
  if (inflight.has(key)) return inflight.get(key)
  const qs = project == null ? '' : `?project=${encodeURIComponent(project)}`
  const request = api.get(`/workbench/layout${qs}`)
    .then((body) => { resolved.value = { ...resolved.value, [key]: body.effective } })
    .catch(() => { if (!(key in resolved.value)) resolved.value = { ...resolved.value, [key]: null } })
    .finally(() => inflight.delete(key))
  inflight.set(key, request)
  return request
}

/** Re-read a project's layout, e.g. after it was saved. The global layout
 * is every inheriting project's base, so re-reading it re-reads them all. */
export function reloadWorkbenchLayout(project = null) {
  if (project != null) return fetchLayout(project)
  const keys = Object.keys(resolved.value)
  return Promise.all([fetchLayout(null),
    ...keys.filter(k => k !== 'global').map(k => fetchLayout(Number(k)))])
}

const projectIdOf = (p) => (p == null || p === '' || !/^\d+$/.test(String(p)) ? null : Number(p))

/**
 * useWorkbenchTheme — the theme `project`'s layout names: a ThemeId, null when
 * it names none (or the read failed), undefined until the server answers.
 */
export function useWorkbenchTheme(project = null) {
  const projectId = computed(() => projectIdOf(toValue(project)))
  watch(projectId, p => fetchLayout(p), { immediate: true })
  return computed(() => {
    const key = keyOf(projectId.value)
    return key in resolved.value ? (resolved.value[key]?.theme ?? null) : undefined
  })
}

/**
 * useWorkbenchSlot — the contribution ids `slot` renders on `project`, in
 * order, plus (feature.section) which open by default.
 *
 * `project` is a getter/ref of a repo id, or null for the global layout.
 */
export function useWorkbenchSlot(slot, project = null, { admin = () => true } = {}) {
  const projectId = computed(() => projectIdOf(toValue(project)))
  watch(projectId, p => fetchLayout(p), { immediate: true })
  const current = computed(() => resolved.value[keyOf(projectId.value)]?.slots?.[slot]
    || defaultSlot(slot, { admin: toValue(admin) }))
  // `?safe=1` keeps every core surface and drops every extension one (I3).
  const order = computed(() => (SAFE_MODE ? current.value.order.filter(isCoreId) : current.value.order))
  const shown = computed(() => new Set(order.value))
  const open = computed(() => new Set(current.value.open || []))
  return { order, shown, open }
}

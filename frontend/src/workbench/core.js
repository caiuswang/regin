// regin's own surfaces as contributions to the workbench's slots. Mirrors
// `lib/workbench/core.py`, pinned by `test_core_registry_matches_client`; keep
// one entry per line. The order is today's order, which is what a project with
// no stored layout renders.
export const CORE = [
  { id: 'core.pipeline', slot: 'nav', defaultOrder: 10 },
  { id: 'core.inbox', slot: 'nav', defaultOrder: 20 },
  { id: 'core.trace', slot: 'nav', defaultOrder: 30, adminOnly: true },
  { id: 'core.memory', slot: 'nav', defaultOrder: 40 },
  { id: 'core.audit', slot: 'nav', defaultOrder: 50 },
  { id: 'core.live', slot: 'nav', defaultOrder: 60 },
  { id: 'core.patterns', slot: 'nav', defaultOrder: 70 },
  { id: 'core.repos', slot: 'nav', defaultOrder: 80 },
  { id: 'core.prompts', slot: 'nav', defaultOrder: 90 },
  { id: 'core.rules', slot: 'nav', defaultOrder: 100 },
  { id: 'core.plans', slot: 'nav', defaultOrder: 110 },
  { id: 'core.schema-drift', slot: 'nav', defaultOrder: 120 },
  { id: 'core.payload-log', slot: 'nav', defaultOrder: 130 },
  { id: 'core.settings', slot: 'nav', defaultOrder: 140 },
  { id: 'core.overview', slot: 'pipeline.tab', defaultOrder: 10 },
  { id: 'core.features', slot: 'pipeline.tab', defaultOrder: 20 },
  { id: 'core.tasks', slot: 'pipeline.tab', defaultOrder: 30 },
  { id: 'core.loop', slot: 'overview.panel', defaultOrder: 10 },
  { id: 'core.project-scope', slot: 'overview.panel', defaultOrder: 20 },
  { id: 'core.features-in-flight', slot: 'overview.panel', defaultOrder: 30 },
  { id: 'core.needs-decision', slot: 'overview.panel', defaultOrder: 40 },
  { id: 'core.run-next', slot: 'overview.panel', defaultOrder: 50 },
  { id: 'core.loose-tasks', slot: 'overview.panel', defaultOrder: 60 },
  { id: 'core.projects', slot: 'overview.panel', defaultOrder: 70 },
  { id: 'core.spec', slot: 'feature.section', defaultOrder: 10 },
  { id: 'core.slices', slot: 'feature.section', defaultOrder: 20 },
  { id: 'core.images', slot: 'feature.section', defaultOrder: 30 },
  { id: 'core.tasks', slot: 'feature.section', defaultOrder: 40, defaultOpen: true },
  { id: 'core.branch', slot: 'feature.section', defaultOrder: 50 },
  { id: 'core.defects', slot: 'feature.section', defaultOrder: 60, defaultOpen: true },
  { id: 'core.sessions', slot: 'feature.section', defaultOrder: 70 },
  { id: 'core.related', slot: 'feature.section', defaultOrder: 80 },
]

/** A slot as it renders with no stored layout — what the server resolves to
 * before its answer arrives. */
export function defaultSlot(slot, { admin = true } = {}) {
  const entries = CORE
    .filter(c => c.slot === slot && (admin || !c.adminOnly))
    .sort((a, b) => a.defaultOrder - b.defaultOrder || a.id.localeCompare(b.id))
  const out = { order: entries.map(c => c.id) }
  if (slot === 'feature.section') out.open = entries.filter(c => c.defaultOpen).map(c => c.id)
  return out
}

/** `core.spec` → `spec`: the key a core view already names its parts by. */
export const coreKey = id => (id.startsWith('core.') ? id.slice(5) : null)

/** `groups` (each `{ links: [{ id, … }] }`) with every link not in `order`
 * dropped and the rest in `order`'s order; a group sits where its first link
 * does, and a group left empty is dropped. */
export function arrangeGroups(groups, order) {
  const rank = new Map(order.map((id, i) => [id, i]))
  return groups
    .map(g => ({ ...g, links: g.links.filter(l => rank.has(l.id)).sort((a, b) => rank.get(a.id) - rank.get(b.id)) }))
    .filter(g => g.links.length)
    .sort((a, b) => rank.get(a.links[0].id) - rank.get(b.links[0].id))
}

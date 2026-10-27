import { formatter } from '../i18n/active'

// One-line summary of a POST /api/memory/reflect response — shared by the
// Memory list header and the Doctor page so the same run reads the same.
export function formatReflectSummary(r) {
  const { t } = formatter()
  const skipped = r.dream_skipped ? t('guidance.reflect_summary.skipped', { n: r.dream_skipped }) : ''
  return t('guidance.reflect_summary.line', {
    examined: r.examined, merged: r.merged, pairs: r.pairs_checked,
    contradictions: r.contradictions, obsoleted: r.obsoleted, synthesized: r.synthesized,
    promoted: r.promoted, held: r.held, dropped: r.dropped, embedded: r.embedded,
    edges: r.edges, topics: r.topics, decayed: r.decayed, skipped,
  })
}

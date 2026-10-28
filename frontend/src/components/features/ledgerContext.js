// The feature page is one controller (`FeatureLedgerView`) and two readings
// of it (the overview and the workbench child routes). The controller owns
// the ledger and every write; the readings inject it, so a ship fired from
// either one is the same write with the same confirm and the same refusal.
import { inject, nextTick, watch } from 'vue'
import { useRoute } from 'vue-router'
import { LEDGER_ANCHORS, SPEC_ANCHOR } from '../../utils/featureLinks'

export const LEDGER_KEY = Symbol('featureLedger')

export function useLedger() {
  const ctx = inject(LEDGER_KEY, null)
  if (!ctx) throw new Error('useLedger() outside FeatureLedgerView')
  return ctx
}

//: The anchors only the workbench draws. The spec is drawn by both readings,
//: so its hash stays on whichever one it was opened on.
export const WORKBENCH_ANCHORS = LEDGER_ANCHORS.filter(a => a !== SPEC_ANCHOR)

/**
 * Hand an arrival's `#hash` to `land` once the ledger has drawn.
 *
 * Once per arrival, not once per render: the ledger is reassigned by every
 * refresh, ship and declare, and an unguarded reveal would yank the reader
 * back to the section after each of them.
 */
export function useArrivalHash(ledger, anchors, land) {
  const route = useRoute()
  let landed = ''
  function check() {
    const anchor = route.hash.slice(1)
    if (!ledger.value || !anchors.includes(anchor) || landed === route.hash) return
    landed = route.hash
    nextTick(() => land(anchor))
  }
  watch(ledger, check, { immediate: true })
  watch(() => route.hash, () => {
    landed = ''
    check()
  })
}

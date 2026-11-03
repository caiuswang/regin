import { onScopeDispose } from 'vue'

// Tells the trace view which of its scroller's scroll events the READER caused,
// and when the reader starts a fresh pull at the top. Identity and direction
// only — no clocks. A scroll counts as the reader's when it moves the way the
// input that armed it points: a wheel/touch/key arms a direction, the scroller's
// `scrollend` (or any other input) disarms it. That is what keeps layout scrolls
// out — scroll anchoring answering a fold moves AGAINST the gesture that caused
// the fold, and programmatic scrolls follow a click or keypress, which disarm.

const KEY_DIR = {
  PageUp: 'up', ArrowUp: 'up', Home: 'up',
  PageDown: 'down', ArrowDown: 'down', End: 'down', ' ': 'down',
}
const SCROLLBAR_GUTTER_PX = 20

export function useDetailsScrollIntent({ getScroller, isTextEntry, onUserScroll, onPull }) {
  // 'up' | 'down' | 'any' (scrollbar drag) | null
  let intent = null
  // A `scrollend` can still be in flight from the scroll BEFORE this input;
  // only one that follows a scroll of the armed gesture ends it.
  let intentScrolled = false
  // Sign of the current uninterrupted wheel run. A pull is a wheel-up that
  // STARTS a run, so momentum that carried the reader onto the top edge is not
  // one; any other input ends the run.
  let wheelRun = 0
  // Ownership is decided once per run, like the browser's own scroll latching:
  // content sliding under a still cursor mid-gesture does not hand the run to
  // whatever pane arrives there.
  let runOwned = false
  // A wheel that chains out of a pane at its edge can be dispatched against
  // the layout AFTER the chained scroll, so its target is whatever slid under
  // the cursor; the element the pointer last hovered is the one it was aimed at.
  let hovered = null
  let touchY = null
  let touchPulled = false
  let lastTop = null

  const atTop = () => (getScroller()?.scrollTop ?? 0) < 1
  const atBottom = () => {
    const s = getScroller()
    return !!s && s.scrollTop + s.clientHeight >= s.scrollHeight - 1
  }

  function isNestedScroller(el) {
    if (el.scrollHeight <= el.clientHeight + 1) return false
    return /(auto|scroll|overlay)/.test(getComputedStyle(el).overflowY)
  }

  function inNestedPane(target, scroller) {
    let el = target instanceof Element ? target : target?.parentElement
    while (el && el !== scroller) {
      if (isNestedScroller(el)) return true
      el = el.parentElement
    }
    return false
  }

  // A gesture over a pane that scrolls on its own belongs to that pane, even
  // once it chains through to the trace scroller at the pane's edge.
  function owns(target) {
    const scroller = getScroller()
    if (!scroller || !(target instanceof Node) || !scroller.contains(target)) return false
    return !inNestedPane(target, scroller)
  }

  function arm(dir) {
    if (dir !== intent) intentScrolled = false
    intent = dir
  }

  function interrupt() {
    intent = null
    wheelRun = 0
  }

  function onWheel(e) {
    const dir = Math.sign(e.deltaY)
    if (!dir) return
    const fresh = wheelRun !== dir
    wheelRun = dir
    if (fresh) runOwned = owns(e.target) && !inNestedPane(hovered, getScroller())
    if (!runOwned) { intent = null; return }
    // A wheel pressing against an edge scrolls nothing, so no scrollend would
    // ever disarm it; leaving it armed would hand the next layout scroll to it.
    if (dir < 0 && atTop()) {
      intent = null
      if (fresh) onPull()
      return
    }
    if (dir > 0 && atBottom()) { intent = null; return }
    arm(dir < 0 ? 'up' : 'down')
  }

  function onTouchStart(e) {
    interrupt()
    touchPulled = false
    touchY = owns(e.target) ? (e.touches?.[0]?.clientY ?? null) : null
  }
  function onTouchMove(e) {
    const y = e.touches?.[0]?.clientY
    if (touchY == null || y == null) return
    const dy = y - touchY
    touchY = y
    if (!dy) return
    arm(dy > 0 ? 'up' : 'down')
    if (dy > 0 && !touchPulled && atTop()) {
      touchPulled = true
      onPull()
    }
  }
  function onTouchEnd() { touchY = null }

  function onKey(e) {
    wheelRun = 0
    // A text field edits with these keys, Space activates a control, and a tab
    // list roves on its arrows; every other scroll key still scrolls the page.
    const t = e.target
    const consumed = isTextEntry(t)
      || (e.key === ' ' && !!t?.closest?.('button, a, summary, [role="button"], [role="tab"]'))
      || (e.key.startsWith('Arrow') && !!t?.closest?.('[role="tab"], [role="tablist"]'))
    const dir = KEY_DIR[e.key]
    const way = e.key === ' ' && e.shiftKey ? 'up' : dir
    if (!dir || consumed || (way === 'up' ? atTop() : atBottom())) { intent = null; return }
    arm(way)
  }

  function onPointerMove(e) { hovered = e.target }

  function onPointerDown(e) {
    hovered = e.target
    wheelRun = 0
    const r = getScroller()?.getBoundingClientRect?.()
    const onScrollbar = r && e.clientX >= r.right - SCROLLBAR_GUTTER_PX && e.clientX <= r.right
      && e.clientY >= r.top && e.clientY <= r.bottom
    if (onScrollbar) arm('any')
    else intent = null
  }

  function isScrollerEvent(e) {
    const scroller = getScroller()
    const el = e?.target
    return !!scroller && (el === scroller || el === document || el === document.scrollingElement)
  }

  function onScroll(e) {
    if (!isScrollerEvent(e)) return
    const top = getScroller().scrollTop ?? 0
    const dir = lastTop == null ? 0 : Math.sign(top - lastTop)
    lastTop = top
    if (!dir) return
    const way = dir < 0 ? 'up' : 'down'
    if (intent === 'any' || intent === way) {
      intentScrolled = true
      onUserScroll(top, way)
    }
  }

  function onScrollEnd(e) {
    if (isScrollerEvent(e) && intentScrolled) intent = null
  }

  function reset() {
    interrupt()
    touchY = null
    touchPulled = false
    lastTop = getScroller()?.scrollTop ?? null
  }

  const passive = { passive: true, capture: true }
  const listeners = [
    ['wheel', onWheel], ['touchstart', onTouchStart], ['touchmove', onTouchMove],
    ['touchend', onTouchEnd], ['touchcancel', onTouchEnd], ['pointerdown', onPointerDown], ['pointermove', onPointerMove],
    ['keydown', onKey], ['scroll', onScroll], ['scrollend', onScrollEnd],
  ]
  for (const [type, fn] of listeners) document.addEventListener(type, fn, passive)
  onScopeDispose(() => {
    for (const [type, fn] of listeners) document.removeEventListener(type, fn, passive)
  })

  return { reset, interrupt }
}

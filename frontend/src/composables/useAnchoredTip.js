import { ref } from 'vue'

// One tip per component, drawn inside the component rather than portalled:
// a portal lands outside a modal dialog, which marks everything outside it
// aria-hidden, so the tip would never be announced there.
export function useAnchoredTip(id) {
  const host = ref(null)
  const tip = ref(null)

  function show(event, text) {
    if (!text || !host.value) return
    const rects = event.currentTarget.getClientRects()
    const anchor = rects[0] || event.currentTarget.getBoundingClientRect()
    const box = host.value.getBoundingClientRect()
    tip.value = { text, left: anchor.left - box.left, top: anchor.bottom - box.top + 4 }
  }

  function hide() { tip.value = null }

  return { host, tip, show, hide, tipId: id }
}

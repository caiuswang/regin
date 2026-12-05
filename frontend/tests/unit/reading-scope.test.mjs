import { test } from 'node:test'
import assert from 'node:assert/strict'
import { createRenderer, h } from 'vue'
import { createFocusMode, provideFocusMode, useFocusMode, DETAIL_LATEST } from '../../src/composables/useFocusMode.js'

const renderer = createRenderer({
  createElement: () => ({}), insert() {}, remove() {}, patchProp() {},
  setElementText() {}, createText: () => ({}), createComment: () => ({}),
  setText() {}, setComment() {}, parentNode: () => null, nextSibling: () => null,
})

test('injected readers isolate mode and expanded ids from trace and sibling hosts', () => {
  const trace = useFocusMode()
  const original = trace.detail.value
  const first = createFocusMode({ defaultDetail: DETAIL_LATEST })
  const second = createFocusMode({ defaultDetail: DETAIL_LATEST })
  let inside
  const Child = { setup() { inside = useFocusMode(); return () => h('div') } }
  const app = renderer.createApp({ setup() { provideFocusMode(first); return () => h(Child) } })
  app.mount({})
  assert.equal(inside, first)
  inside.setDetail('full')
  inside.toggleManuallyOpen('same-span')
  inside.openFold('same-turn', 'latest')
  assert.equal(second.detail.value, DETAIL_LATEST)
  assert.equal(second.isManuallyOpen('same-span'), false)
  assert.equal(second.isFoldOpen('same-turn', 'latest'), false)
  assert.equal(trace.detail.value, original)
  second.resetForTrace()
  assert.equal(inside.isManuallyOpen('same-span'), true)
  app.unmount()
})

test('独立阅读器的偏好不写入会话阅读设置', () => {
  const writes = []
  globalThis.window = { localStorage: { setItem: (...args) => writes.push(args) } }
  try {
    const state = createFocusMode({ defaultDetail: DETAIL_LATEST })
    state.toggleLatest()
    assert.equal(state.detail.value, 'full')
    state.toggleCondensed()
    assert.equal(state.detail.value, 'focus')
    assert.deepEqual(writes, [])
  } finally { delete globalThis.window }
})

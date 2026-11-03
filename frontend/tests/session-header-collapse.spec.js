/**
 * Trace header details: one visibility state shared by the Details buttons, H
 * and the reader's own scrolling. A reader scroll past the expanded header's
 * height folds it (≥lg); a reader scroll that reaches the top, or a fresh pull
 * while already there, unfolds it. Nothing but reader input reveals — layout
 * and programmatic scrolls are told apart by input identity and direction, not
 * by a time window, so these specs drive real wheel/keyboard input.
 */
import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'
import { setTraceScrollTop, traceScrollTop, wheelOverTrace } from './helpers/traceScroller.js'

async function seedScrollableSession(page) {
  const traceId = randomUUID()
  const spans = []
  // Long assistant bodies so the page stays tall even after the header folds.
  const filler = 'Lorem ipsum dolor sit amet, consectetur adipiscing elit. '.repeat(30)
  // 20 roots stays under the /map page size (50), so "load older" never
  // fires at the top and yanks the scroll back down mid-assertion.
  for (let i = 0; i < 20; i++) {
    const pid = `p-${traceId.slice(0, 8)}-${i}`
    spans.push({
      trace_id: traceId,
      span_id: pid,
      parent_id: null,
      name: 'prompt',
      start_time: `2026-05-09T10:${String(i).padStart(2, '0')}:00`,
      attributes: { text: `prompt number ${i} — padding the feed so the page scrolls`, is_test: true },
    })
    spans.push({
      trace_id: traceId,
      span_id: `a-${traceId.slice(0, 8)}-${i}`,
      parent_id: pid,
      name: 'assistant_response',
      start_time: `2026-05-09T10:${String(i).padStart(2, '0')}:05`,
      attributes: { text: filler, is_test: true },
    })
  }
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  expect(token).toBeTruthy()
  expect((await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` }, data: spans,
  })).ok()).toBeTruthy()
  return traceId
}

const wheel = wheelOverTrace

// A scroll that has fully settled — `scrollend` is what disarms the reader
// gate, so a programmatic scroll issued before it would still ride the wheel.
const settled = (page) => page.evaluate(() => new Promise((resolve) => {
  const el = document.querySelector('[data-trace-scroller]') || document.querySelector('.content-scroll')
  let last = el.scrollTop
  let still = 0
  const tick = () => {
    still = el.scrollTop === last ? still + 1 : 0
    last = el.scrollTop
    if (still >= 10) resolve()
    else requestAnimationFrame(tick)
  }
  requestAnimationFrame(tick)
}))

async function openAtTop(page, width, height) {
  await page.setViewportSize({ width, height })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)
  await expect(page.getByTestId('trace-vitals-strip')).toBeVisible({ timeout: 10_000 })
  // The view may land on the newest turn; a programmatic jump is not reader
  // input, so it leaves the details alone.
  // Re-issued until it holds: the initial landing may still be settling.
  await expect.poll(async () => {
    await settled(page)
    await setTraceScrollTop(page, 0)
    await settled(page)
    return traceScrollTop(page)
  }).toBe(0)
  return traceId
}

function details(page) {
  const vitals = page.getByTestId('trace-vitals-strip')
  const digest = page.getByTestId('trace-header-digest')
  const toggle = page.getByTestId('header-details-toggle')
  return {
    toggle,
    async expanded() {
      await expect(vitals).toBeVisible()
      await expect(digest).toHaveCount(0)
      await expect(toggle).toHaveAttribute('aria-expanded', 'true')
    },
    async collapsed() {
      await expect(digest).toBeVisible()
      await expect(vitals).toBeHidden()
      await expect(toggle).toHaveAttribute('aria-expanded', 'false')
    },
  }
}

test('test_details_manual_and_scroll_transitions', async ({ page }) => {
  await openAtTop(page, 1440, 900)
  const d = details(page)
  await d.expanded()

  const hideWith = {
    H: () => page.keyboard.press('h'),
    button: () => d.toggle.click(),
  }
  for (const [via, hide] of Object.entries(hideWith)) {
    // Hidden at the top stays hidden until something asks for it back.
    await hide()
    await d.collapsed()

    // A new downward pull at the top expands once — no dwell, no meter.
    await wheel(page, -60)
    await d.expanded()
    await wheel(page, -60, 3)
    await d.expanded()

    // A deliberate scroll past the expanded header collapses, however the
    // details were last shown.
    await wheel(page, 1500)
    await d.collapsed()

    // Deep in the feed nothing may paint between the collapsed header and
    // the transcript.
    await wheel(page, 1500)
    const covered = await page.evaluate(() => {
      const header = document.querySelector('[data-testid="trace-sticky-header"]')
      const region = document.querySelector('[data-trace-scroller]')
      if (!header) return null
      if (region) return header.getBoundingClientRect().bottom <= region.getBoundingClientRect().top + 1
      const scroller = document.querySelector('.content-scroll')
      const el = document.elementFromPoint(window.innerWidth / 2, scroller.getBoundingClientRect().top + 2)
      return el ? header.contains(el) : false
    })
    expect(covered, `collapsed header overlaps the transcript (${via} round)`).toBe(true)

    // Scrolling back to the top expands.
    await wheel(page, -4000, 6)
    await expect.poll(() => traceScrollTop(page)).toBe(0)
    await d.expanded()
    await settled(page)
  }

  // Keyboard scrolling with a control focused in the transcript does the same.
  await page.getByTestId('header-details-toggle').click()
  await d.collapsed()
  await wheel(page, -60)
  await d.expanded()
  // Bounded at this width: the transcript region is its own scroller, and a
  // scroll key moves the scroller that holds focus.
  await page.locator('[data-trace-scroller] button').first().focus()
  await settled(page)
  await setTraceScrollTop(page, 0)
  await settled(page)
  await page.keyboard.press('End')
  await settled(page)
  await d.collapsed()
  await page.keyboard.press('Home')
  await expect.poll(() => traceScrollTop(page)).toBe(0)
  await d.expanded()
})

test('test_details_ignore_non_user_scroll', async ({ page }) => {
  await openAtTop(page, 1440, 900)
  const d = details(page)

  await page.keyboard.press('h')
  await d.collapsed()

  // A reader scroll that has ended leaves nothing armed behind it.
  await wheel(page, 40)
  await settled(page)
  await d.collapsed()

  // Programmatic scrolls in both directions, including back onto the top edge.
  await setTraceScrollTop(page, 1500)
  await setTraceScrollTop(page, 0)
  await d.collapsed()

  // History prepend and live append: content inserted above (scroll anchoring
  // answers with a layout scroll) and below the reading position, then gone.
  await setTraceScrollTop(page, 600)
  await page.evaluate(() => {
    const el = document.querySelector('[data-trace-scroller]') || document.querySelector('.content-scroll')
    const mk = (id) => Object.assign(document.createElement('div'), { id, style: 'height:700px' })
    el.prepend(mk('e2e-prepend'))
    el.append(mk('e2e-append'))
  })
  await page.evaluate(() => {
    document.getElementById('e2e-prepend')?.remove()
    document.getElementById('e2e-append')?.remove()
  })
  await setTraceScrollTop(page, 0)
  await d.collapsed()

  // Follow-tail on and off: its scroll to the newest span is programmatic.
  const pill = page.locator('button.follow-pill')
  await pill.click()
  await expect(pill).toContainText('Following')
  await settled(page)
  await setTraceScrollTop(page, 0)
  await d.collapsed()

  // Viewport resizes, across lg and back.
  await page.setViewportSize({ width: 1280, height: 700 })
  await page.setViewportSize({ width: 900, height: 900 })
  await page.setViewportSize({ width: 1440, height: 900 })
  await setTraceScrollTop(page, 0)
  await expect(page.getByTestId('trace-header-digest')).toBeVisible()

  // An explicit Show still works afterwards.
  await d.toggle.click()
  await d.expanded()
})

async function injectControls(page) {
  await page.evaluate(() => {
    const el = document.querySelector('[data-trace-scroller]') || document.querySelector('.content-scroll')
    const box = document.createElement('div')
    box.innerHTML = `
      <input data-testid="e2e-input" />
      <div data-testid="e2e-editable" contenteditable="true" style="min-height:20px"></div>
      <div data-testid="e2e-pane" style="height:160px;overflow:auto">
        <div style="height:3000px">nested pane</div>
      </div>`
    el.prepend(box)
  })
}

// Park the pane at one edge so the wheel chains through to the trace
// scroller, and prove the pointer is really over the pane before wheeling.
async function wheelOverPane(page, pane, edge, deltaY) {
  await pane.evaluate((el, e) => { el.scrollTop = e === 'bottom' ? el.scrollHeight : 0 }, edge)
  await settled(page)
  const box = await pane.boundingBox()
  const x = box.x + box.width / 2
  const y = box.y + box.height / 2
  expect(await pane.evaluate((el, p) => el.contains(document.elementFromPoint(p.x, p.y)), { x, y })).toBe(true)
  await page.mouse.move(x, y)
  await page.mouse.wheel(0, deltaY)
  await settled(page)
}

async function typeHEverywhere(page) {
  for (const id of ['e2e-input', 'e2e-editable']) {
    await page.getByTestId(id).click()
    await page.keyboard.press('h')
    await page.keyboard.press('H')
  }
  await expect(page.getByTestId('e2e-input')).toHaveValue('hH')
}

test('test_details_input_and_responsive_access', async ({ page }) => {
  // Desktop.
  await openAtTop(page, 1440, 900)
  const d = details(page)
  await injectControls(page)

  await typeHEverywhere(page)
  await d.expanded()

  // A gesture over a nested scrolling pane belongs to that pane, even once it
  // chains through to the trace scroller at the pane's edge.
  const pane = page.getByTestId('e2e-pane')
  await wheelOverPane(page, pane, 'bottom', 1500)
  await d.expanded()

  // Back at the top (programmatically — that alone reveals nothing), an
  // upward wheel over the pane is the pane's, not a pull on the transcript.
  await d.toggle.click()
  await d.collapsed()
  await setTraceScrollTop(page, 0)
  await settled(page)
  await d.collapsed()
  await wheelOverPane(page, pane, 'top', -1500)
  await d.collapsed()

  // Show through the keyboard-accessible control.
  await d.toggle.focus()
  await page.keyboard.press('Enter')
  await d.expanded()

  // Narrow mobile: the full header scrolls away, so the compact strip carries
  // the toggle, and showing brings the details into view.
  await openAtTop(page, 390, 844)
  await injectControls(page)
  await typeHEverywhere(page)
  await d.expanded()

  await d.toggle.click()
  await d.collapsed()
  await wheel(page, 1500)
  await settled(page)
  const compact = page.getByTestId('compact-details-toggle')
  await expect(compact).toBeVisible()
  await expect(compact).toHaveAttribute('aria-expanded', 'false')
  await compact.focus()
  await page.keyboard.press('Enter')
  await expect(page.getByTestId('trace-vitals-strip')).toBeInViewport()
  await d.expanded()
})

// The expanded title column is `flex-1` beside a ~500-600px intrinsic actions
// column. With a basis of 0 it never overflowed the header's own flex line, so
// instead of wrapping the actions onto a second row the title shrank — to 41px
// at 1024px, where a 22-character title rendered as a 0×630px column of single
// characters. A zero-width h1 also reads as hidden, so it took
// `trace-agent-pane.spec.js`'s <xl deep-link case down with it.
//
// The bar is deliberately stated for a SHORT title on a session with no
// subagents (the narrower actions column): a long title beside the extra
// Agents button legitimately wraps to several lines at some widths.
test('a short expanded title keeps a readable column below xl', async ({ page }) => {
  // A short, fixed title so the geometry bar is about the COLUMN width, not
  // about how many lines this particular string happens to need.
  const traceId = randomUUID()
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  expect((await page.request.post('/api/session-spans', {
    headers: { Authorization: `Bearer ${token}` },
    data: [{
      trace_id: traceId, span_id: `p-${traceId.slice(0, 8)}`, parent_id: null,
      name: 'prompt', start_time: '2026-05-09T10:00:00',
      attributes: { text: 'header width fixture', is_test: true },
    }],
  })).ok()).toBeTruthy()

  for (const width of [1024, 1152, 1280, 1440]) {
    await page.setViewportSize({ width, height: 900 })
    await page.goto(`/trace/sessions/${traceId}`)
    const title = page.locator('header h1.text-2xl')
    await expect(title, `expanded title must render at ${width}px`).toBeVisible({ timeout: 10_000 })
    const box = await title.boundingBox()
    expect(box.width, `title must keep a readable width at ${width}px`).toBeGreaterThan(240)
    expect(box.height, `a 20-char title must fit one line at ${width}px`).toBeLessThan(40)
  }
})

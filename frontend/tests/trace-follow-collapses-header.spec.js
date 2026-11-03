/**
 * Following the tail folds the header. `enableFollow` reaches the bottom with a
 * PROGRAMMATIC scroll, which the details state deliberately ignores — so on a
 * freshly-opened trace the pill used to stick the reader to the newest span
 * with ~200px of header still pinned above it. The fold is therefore asked for
 * explicitly, and these tests pin what must NOT come with it: no lock-out (the
 * reader's scroll back to the top still reveals), no re-expand when following
 * stops, nothing at all below lg, and no reveal on a resize.
 */
import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'
import { traceScrollTop, wheelOverTrace } from './helpers/traceScroller.js'

async function seedScrollableSession(page) {
  const traceId = randomUUID()
  const spans = []
  const filler = 'Lorem ipsum dolor sit amet, consectetur adipiscing elit. '.repeat(30)
  for (let i = 0; i < 20; i++) {
    const pid = `p-${traceId.slice(0, 8)}-${i}`
    spans.push({
      trace_id: traceId, span_id: pid, parent_id: null, name: 'prompt',
      start_time: `2026-05-09T10:${String(i).padStart(2, '0')}:00`,
      attributes: { text: `prompt number ${i} — padding the feed so the page scrolls`, is_test: true },
    })
    spans.push({
      trace_id: traceId, span_id: `a-${traceId.slice(0, 8)}-${i}`, parent_id: pid,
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

const pill = (page) => page.locator('button.follow-pill')

test('Follow latest folds the header without locking it shut', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)

  const vitals = page.getByTestId('trace-vitals-strip')
  const digest = page.getByTestId('trace-header-digest')

  // Fresh navigation, scroll at the top: header fully expanded.
  await expect(vitals).toBeVisible({ timeout: 10_000 })
  await expect(digest).toBeHidden()
  await expect(pill(page)).toContainText('Follow latest')

  await pill(page).click()
  await expect(pill(page)).toContainText('Following')
  await expect(digest).toBeVisible()
  await expect(vitals).toBeHidden()

  // The reader scrolling back to the top brings the header back.
  await wheelOverTrace(page, -3000, 12)
  await expect.poll(() => traceScrollTop(page),
    { message: 'scroller actually reached the top' }).toBe(0)
  await expect(vitals).toBeVisible()
  await expect(digest).toBeHidden()
})

test('leaving follow-tail does not push the header back open', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)

  const vitals = page.getByTestId('trace-vitals-strip')
  const digest = page.getByTestId('trace-header-digest')
  await expect(vitals).toBeVisible({ timeout: 10_000 })

  await pill(page).click()
  await expect(digest).toBeVisible()

  // Stopping the auto-scroll is not a request for the header back; re-expanding
  // here would shove the transcript down under a reader who only wanted it to
  // hold still.
  await pill(page).click()
  await expect(pill(page)).toContainText('Follow latest')
  await page.waitForTimeout(400)
  await expect(digest).toBeVisible()
  await expect(vitals).toBeHidden()
})

test('below lg the follow pill leaves the header alone', async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 900 })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)

  const vitals = page.getByTestId('trace-vitals-strip')
  await expect(vitals).toBeVisible({ timeout: 10_000 })

  // The header isn't sticky here, so folding it would only unmount the strips
  // out from under the reader — and the isLgUp watch would undo it anyway.
  await pill(page).click()
  await expect(pill(page)).toContainText('Following')
  await page.waitForTimeout(600)
  await expect(vitals).toBeVisible()
})

test('the follow-fold is recoverable after a prior H press', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)

  const vitals = page.getByTestId('trace-vitals-strip')
  const digest = page.getByTestId('trace-header-digest')
  await expect(vitals).toBeVisible({ timeout: 10_000 })

  // H twice used to leave a hidden manual pin that stranded the follow-fold.
  await page.keyboard.press('h')
  await expect(digest).toBeVisible()
  await page.keyboard.press('h')
  await expect(vitals).toBeVisible()

  await pill(page).click()
  await expect(digest).toBeVisible()
  await expect(vitals).toBeHidden()

  await wheelOverTrace(page, -3000, 12)
  await expect.poll(() => traceScrollTop(page),
    { message: 'scroller actually reached the top' }).toBe(0)
  await expect(vitals).toBeVisible()
})

test('a resize below lg keeps the follow-fold and its toggle reachable', async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 })
  const traceId = await seedScrollableSession(page)
  await page.goto(`/trace/sessions/${traceId}`)

  const vitals = page.getByTestId('trace-vitals-strip')
  const digest = page.getByTestId('trace-header-digest')
  await expect(vitals).toBeVisible({ timeout: 10_000 })

  await pill(page).click()
  await expect(digest).toBeVisible()

  // A resize is not reader input, so it reveals nothing; below lg the header
  // isn't sticky, so the compact strip carries the way back.
  await page.setViewportSize({ width: 900, height: 900 })
  await expect(digest).toBeAttached()
  await expect(vitals).toHaveCount(0)
  const compact = page.getByTestId('compact-details-toggle')
  await expect(compact).toHaveAttribute('aria-expanded', 'false')
  // Stop following first: an active follow-tail sticks the page back to the
  // bottom under any scroll toward the details.
  await pill(page).click()
  await expect(pill(page)).toContainText('Follow latest')
  await compact.click()
  await expect(vitals).toBeInViewport()
})

/**
 * Feature #201 S3 — the Kimi Code and Claude Code session marks are the
 * bundled official assets recorded in assets/providers/provenance.json,
 * rendered whole at both icon sizes (list row = md, phone card = sm) in both
 * themes, with the provider name still exposed to assistive tech.
 */
import { readFileSync } from 'node:fs'
import { test, expect } from './auth-fixture.js'

const PROVENANCE = JSON.parse(readFileSync(
  new URL('../src/assets/providers/provenance.json', import.meta.url), 'utf8'))

const SERVER_NOW = '2026-07-10T13:00:00.000000'

const PROVIDERS = [
  { kind: 'kimi', file: 'kimi-code.png', label: 'Kimi Code session', id: 'session_f201aaaa-0000-4000-8000-000000000001' },
  { kind: 'claude', file: 'claude-code.png', label: 'Claude Code session', id: 'f201bbbb-0000-4000-8000-000000000002' },
]

const LAYOUTS = [
  { name: 'list row', size: 'md', px: 28, viewport: { width: 1280, height: 900 }, scope: '.srow' },
  { name: 'card', size: 'sm', px: 22, viewport: { width: 375, height: 800 }, scope: '.slist__cards' },
]

function row({ id, kind }) {
  return {
    trace_id: id, title: `MARK_${kind}`,
    status: 'ended', ended_reason: null, is_test: 0,
    started_at: '2026-07-10T11:00:00.000000', last_seen: '2026-07-10T12:00:00.000000',
    span_count: 3, file_edits: 1, tool_calls: 2, skill_reads: 0,
    rule_checks: 0, plans: 0, prompts: 1,
    agent_type: kind, agent_kind: kind, origin: 'session',
    category: 'user', is_workflow: false, is_run: false,
    model: null, cwd: null, repos: [], primary_repo: null, is_multi_repo: false,
    context_pct: null, context_pct_all: null, active_work_ms: null,
    active_pct: null, idle_ms: null, tags: [],
  }
}

async function mockList(page) {
  const rows = PROVIDERS.map(row)
  await page.route('**/api/sessions?*', route => route.fulfill({ json: {
    items: rows, sessions: rows,
    pagination: { next_cursor: null, size: 50, has_next: false },
    tag_counts: {}, builtin_tags: [], repo_counts: {},
    total_count: rows.length, active_count: 0,
    server_now: SERVER_NOW, server_now_utc: '2026-07-10T09:00:00.000Z',
  } }))
  await page.route('**/api/session-tags', route => route.fulfill({ json: { tags: [] } }))
}

async function measure(icon) {
  return icon.evaluate(async (el) => {
    const img = el.querySelector('img')
    if (!img) return { img: false, svg: !!el.querySelector('svg') }
    await img.decode()
    const bytes = await (await fetch(img.currentSrc)).arrayBuffer()
    const digest = await crypto.subtle.digest('SHA-256', bytes)
    const box = el.getBoundingClientRect()
    const r = img.getBoundingClientRect()
    const style = getComputedStyle(img)
    return {
      img: true,
      svg: !!el.querySelector('svg'),
      sha256: [...new Uint8Array(digest)].map(b => b.toString(16).padStart(2, '0')).join(''),
      natural: [img.naturalWidth, img.naturalHeight],
      box: [box.left, box.top, box.width, box.height],
      rendered: [r.left, r.top, r.width, r.height],
      objectFit: style.objectFit,
      opacity: style.opacity,
      filter: style.filter,
      overflow: getComputedStyle(el).overflow,
    }
  })
}

test('test_provider_marks_match_official_assets', async ({ page }) => {
  await mockList(page)
  for (const layout of LAYOUTS) {
    await page.setViewportSize(layout.viewport)
    for (const theme of ['light', 'dark']) {
      await page.goto('/trace/sessions')
      await page.evaluate(t => { document.documentElement.dataset.theme = t }, theme)
      for (const p of PROVIDERS) {
        const where = `${p.kind} ${layout.name} ${theme}`
        const src = PROVENANCE[p.file]
        const icon = page.locator(`${layout.scope} .agent-icon--${p.kind}.agent-icon--size-${layout.size}`).first()
        await expect(icon, where).toBeVisible({ timeout: 15_000 })
        await expect(icon, where).toHaveAttribute('role', 'img')
        await expect(icon, where).toHaveAttribute('aria-label', p.label)

        const m = await measure(icon)
        expect(m.img, `${where}: bundled raster mark`).toBe(true)
        expect(m.svg, `${where}: no substitute glyph`).toBe(false)
        expect(m.sha256, `${where}: bytes match provenance`).toBe(src.sha256)
        expect(m.natural, `${where}: source geometry`).toEqual([src.width, src.height])

        const [bx, by, bw, bh] = m.box
        const [rx, ry, rw, rh] = m.rendered
        expect(bw, `${where}: chip size`).toBeCloseTo(layout.px, 0)
        expect(bh).toBeCloseTo(layout.px, 0)
        expect(m.objectFit, `${where}: aspect preserved`).toBe('contain')
        expect(rw / rh, `${where}: no stretch`).toBeCloseTo(src.width / src.height, 2)
        expect(rx, `${where}: not clipped left`).toBeGreaterThanOrEqual(bx - 0.5)
        expect(ry, `${where}: not clipped top`).toBeGreaterThanOrEqual(by - 0.5)
        expect(rx + rw, `${where}: not clipped right`).toBeLessThanOrEqual(bx + bw + 0.5)
        expect(ry + rh, `${where}: not clipped bottom`).toBeLessThanOrEqual(by + bh + 0.5)
        expect(rx + rw / 2, `${where}: centred x`).toBeCloseTo(bx + bw / 2, 0)
        expect(ry + rh / 2, `${where}: centred y`).toBeCloseTo(by + bh / 2, 0)
        expect(m.opacity, `${where}: full contrast`).toBe('1')
        expect(m.filter, `${where}: unfiltered`).toBe('none')
      }
    }
  }
})

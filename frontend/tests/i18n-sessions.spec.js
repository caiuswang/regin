/**
 * Feature #183 S4 — the sessions area in zh-CN: the page chrome is Chinese,
 * and the builtin session-tag facet labels translate by their stable slug,
 * the server's own label standing in for a slug no locale knows.
 */
import { test, expect } from './auth-fixture.js'

test.use({ viewport: { width: 1280, height: 900 } })

const SERVER_NOW = '2026-07-10T13:00:00.000000'
const SERVER_NOW_UTC = '2026-07-10T09:00:00.000Z'

function row(id) {
  return {
    trace_id: id, title: `I18N_FIXTURE_${id.slice(0, 8)}`,
    status: 'ended', ended_reason: null, is_test: 0,
    started_at: '2026-07-10T11:00:00.000000', last_seen: '2026-07-10T12:00:00.000000',
    span_count: 3, file_edits: 1, tool_calls: 2, skill_reads: 0,
    rule_checks: 0, plans: 0, prompts: 1,
    agent_type: 'claude', agent_kind: 'claude', origin: 'session',
    category: 'user', is_workflow: false, is_run: false,
    model: null, cwd: null, repos: [], primary_repo: null, is_multi_repo: false,
    context_pct: null, context_pct_all: null, active_work_ms: null,
    active_pct: null, idle_ms: null,
    tags: [{ slug: 'user', source: 'auto', builtin: true }],
  }
}

async function mockList(page) {
  const rows = [row('11111111-aaaa-4aaa-8aaa-111111111111')]
  await page.route('**/api/sessions?*', route => route.fulfill({ json: {
    items: rows, sessions: rows,
    pagination: { next_cursor: null, size: 50, has_next: false },
    tag_counts: { user: 1, system: 2, 'not-a-known-slug': 3 },
    builtin_tags: [
      { slug: 'topic-proposal', label: 'Topic proposal' },
      { slug: 'system', label: 'System' },
      { slug: 'not-a-known-slug', label: 'Server wording' },
      { slug: 'user', label: 'User' },
    ],
    repo_counts: {}, total_count: 1, active_count: 0,
    server_now: SERVER_NOW, server_now_utc: SERVER_NOW_UTC,
  } }))
  await page.route('**/api/session-tags', route => route.fulfill({ json: { tags: [] } }))
}

const zhCN = page => page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))

test('test_sessions_area_has_no_raw_text', async ({ page }) => {
  await zhCN(page)
  await mockList(page)
  await page.goto('/trace/sessions')
  await expect(page.locator('h1.page-title')).toHaveText('追踪')
  await expect(page.getByRole('link', { name: '会话' }).or(page.getByRole('tab', { name: '会话' })).first()).toBeVisible()
  await expect(page.locator('.srow')).toHaveCount(1)
})

test('builtin session tag labels translate by stable key, server label otherwise', async ({ page }) => {
  await zhCN(page)
  await mockList(page)
  await page.goto('/trace/sessions')
  await page.getByRole('button', { name: '筛选', exact: true }).click()
  const facet = page.locator('.filters-panel .facet', { hasText: '标签' })
  await expect(facet.locator('.chip', { hasText: '系统' })).toHaveCount(1)
  await expect(facet.locator('.chip', { hasText: '用户' })).toHaveCount(1)
  await expect(facet.locator('.chip', { hasText: 'Server wording' })).toHaveCount(1)
  await expect(facet.locator('.chip', { hasText: 'System' })).toHaveCount(0)
})

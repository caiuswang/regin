/**
 * Feature #183 / D347 — a defect's expanded facts word the fix task's status
 * and the blame event in the reader's locale, not as raw enum values.
 */
import { test, expect } from './auth-fixture.js'

const row = {
  id: 9347, symptom: 'Rich editor broke', status: 'closed', feature_id: 1, feature_title: 'F',
  project_id: null, opened_at: '2026-10-27 09:00:00', closed_at: '2026-10-27 10:00:00',
  blamed_event_kind: 'build_started', missing_check: 'a check', suspect_paths: [],
  triage_reason: null, queue_position: null, attachments: [], fix_task_id: 680, fix_state: 'done',
}

test('expanded defect facts are translated in zh-CN', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))
  await page.route(/\/api\/defects(\?.*)?$/, route => {
    if (route.request().method() !== 'GET') return route.fallback()
    return route.fulfill({ json: {
      items: [row],
      pagination: { strategy: 'offset', total: 1, page: 0, size: 50, has_next: false, has_prev: false },
      population: 1, extras: {}, applied: { sort: 'opened:desc', filters: {} },
    } })
  })
  await page.goto('/defects')
  await page.getByTestId('defect-toggle-9347').click()
  const facts = page.getByTestId('defect-body-9347').locator('.facts')
  await expect(facts).toContainText('已完成')
  await expect(facts).toContainText('开始构建')
  await expect(facts).not.toContainText('build_started')
})

/**
 * Feature #183 S3 — the pipeline area in zh-CN: the page chrome is Chinese,
 * and a feature's next step is worded client-side from the server's
 * `kind` + `params`, the server's own label standing in where no key does.
 */
import { test, expect } from './auth-fixture.js'

test.use({ viewport: { width: 1280, height: 900 } })

function feature(over = {}) {
  return {
    id: 501, title: 'Sliced feature', origin: 'native', external_ref: null,
    stage: 'spec', blurb: '', rounds: 0, sessions: 0, tasks: 0, tasks_done: 0,
    cost_usd: null, gaps: { no_usage_captured: 0 },
    defects: { total: 0, open: 0, escapes: 0 },
    last_activity: '2026-10-27 09:05:00',
    next_step: { kind: 'slice', label: 'Transcribe 3 slices', target: '/features/501#slices', params: { count: 3 } },
    ...over,
  }
}

async function stubIndex(page, items) {
  await page.route(/\/api\/features(\?.*)?$/, route => {
    if (route.request().method() !== 'GET') return route.fallback()
    return route.fulfill({ json: {
      items,
      pagination: { strategy: 'offset', total: items.length, page: 0, size: 50, has_next: false, has_prev: false },
      population: items.length,
      extras: { stage_counts: { all: items.length, spec: items.length, building: 0, shipped: 0, escaped: 0 },
                unattributed_defects: 0, attribution: null },
      applied: { sort: 'activity:desc', filters: {} },
    } })
  })
}

const EN_DEFECTS_SUBLINE = "Every defect, open or closed, triaged or not."
const ZH_DEFECTS_SUBLINE = "所有缺陷，无论是否关闭、是否已分诊。"

const zhCN = page => page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))

test('test_pipeline_area_has_no_raw_text', async ({ page }) => {
  await zhCN(page)
  await page.goto('/pipeline')
  await expect(page.locator('h1.page-title')).toHaveText('流水线')
  // The loop's stage headings arrive from the server in English (both themes).
  await expect(page.getByTestId('loop-features').locator('h2')).toHaveText('功能')
  await expect(page.getByTestId('loop-tasks').locator('h2')).toHaveText('任务')
  await expect(page.getByTestId('loop-defects').locator('h2')).toHaveText('缺陷')
  await expect(page.getByRole('tab', { name: '概览' }).or(page.getByRole('link', { name: '概览' })).first()).toBeVisible()
})

test('test_next_step_carries_params_for_client_translation', async ({ page }) => {
  await zhCN(page)
  await stubIndex(page, [
    feature(),
    feature({ id: 502, title: 'Unknown step', next_step: { kind: 'later', label: 'Server wording', target: '/features/502', params: {} } }),
  ])
  await page.goto('/features')
  await expect(page.getByTestId('feature-row-501').getByTestId('feature-next-step')).toHaveText('下一步：转录 3 个切片')
  await expect(page.getByTestId('feature-row-502').getByTestId('feature-next-step')).toHaveText('下一步：Server wording')
})

test('en keeps the server label for next step', async ({ page }) => {
  await stubIndex(page, [feature()])
  await page.goto('/features')
  await expect(page.getByTestId('feature-row-501').getByTestId('feature-next-step')).toHaveText('Next: Transcribe 3 slices')
})

test('a published header subline follows a locale switch', async ({ page }) => {
  await page.goto('/defects')
  const subline = page.getByTestId('pipeline-subline')
  await expect(subline).toHaveText(EN_DEFECTS_SUBLINE)
  await page.locator('aside.sidebar').getByTestId('locale-switcher').getByRole('button', { name: '简体中文' }).click()
  await expect(subline).toHaveText(ZH_DEFECTS_SUBLINE)
})

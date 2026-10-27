/**
 * Feature #183 S5 — the guidance area in zh-CN: each page's own chrome is
 * Chinese, against the real API (patterns, rules, prompts, memory).
 */
import { test, expect } from './auth-fixture.js'

test.use({ viewport: { width: 1280, height: 900 } })

const zhCN = page => page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))

test('test_guidance_area_has_no_raw_text', async ({ page }) => {
  await zhCN(page)

  await page.goto('/patterns')
  await expect(page.locator('h1.page-title')).toHaveText('模式与技能')
  await expect(page.locator('.page-eyebrow')).toHaveText('资料库')

  await page.goto('/skills')
  await expect(page.locator('h1.page-title')).toHaveText('模式与技能')
  await expect(page.locator('.page-subtitle')).not.toContainText('Skill packs')

  await page.goto('/rules')
  await expect(page.locator('h1.page-title')).toHaveText('规则')

  await page.goto('/prompt-templates')
  await expect(page.locator('h1.page-title')).toHaveText('提示词')

  await page.goto('/memory')
  await expect(page.getByRole('heading', { level: 1, name: '记忆' })).toBeVisible()
})

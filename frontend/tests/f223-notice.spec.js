import { test, expect } from './auth-fixture.js'
import { importCodexSample } from './helpers/codexRollout.js'

test('test_codex_transcript_user_notice', async ({ page }) => {
  const sid = '12000000-0000-4000-8000-000000000004'
  importCodexSample(sid, rows => {
    const notice = rows.find(row => row.payload.item?.id === 'notice')
    delete notice.payload.item.arguments
    return rows
  })
  importCodexSample(sid)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`/trace/sessions/${sid}`)
  for (const text of ['开始检查', '检查结束']) {
    await expect(page.getByText(text, { exact: true })).toHaveCount(1)
    await expect(page.getByText(text, { exact: true })).toBeVisible()
  }
  const bodies = page.getByTestId('user-notice-body')
  await expect(bodies).toHaveCount(1)
  await assertNotice(bodies.first())
  await page.getByRole('button', { name: 'Show span details' }).click()
  await bodies.first().locator('..').locator('[tabindex="0"]').click()
  await expect(bodies).toHaveCount(2)
  await assertNotice(bodies.last())
  await expect(page.getByRole('row').filter({ has: page.getByText('output', { exact: true }) })).toContainText('delivered')
  await page.getByRole('button', { name: 'View in Messages' }).click()
  const message = page.locator('li[id^="msg-"]')
  await expect(message).toHaveCount(1)
  await expect(message.getByText('进度', { exact: true })).toBeVisible()
  await expect(message.locator('p')).toHaveText(['第一段', '第二段'])
  expect(errors).toEqual([])
})

async function assertNotice(body) {
  await expect(body.getByText('进度', { exact: true })).toBeVisible()
  await expect(body.locator('p')).toHaveText(['第一段', '第二段'])
}

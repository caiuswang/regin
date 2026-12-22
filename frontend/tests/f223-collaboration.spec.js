import { expect, test } from './auth-fixture.js'
import { importCodexSample } from './helpers/codexRollout.js'

const sid = '10000000-0000-4000-8000-000000000023'
const child = '10000000-0000-4000-8000-000000000002'

test('test_codex_collaboration_activity_projection', async ({ page }) => {
  importCodexSample(sid, rows => rows.flatMap(row => {
    const item = row.payload?.item
    if (item?.kind !== 'interacted') return [row]
    return [row, { ...row, payload: { ...row.payload, item: { ...item, id: 'activity-only' } } }]
  }))
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.setViewportSize({ width: 1536, height: 1000 })
  await page.goto(`/trace/sessions/${sid}`)
  const cards = page.getByTestId('collaboration-card')
  const byOperation = op => cards.filter({ has: page.getByTitle(op, { exact: true }) })
  const spawn = byOperation('spawn_agent')
  await expect(spawn).toContainText('/root/worker')
  await expect(spawn).toContainText('started')
  await expect(spawn).toContainText(/encrypted/i)
  const send = byOperation('send_message')
  await expect(send).toHaveCount(1)
  await expect(send).toContainText('继续检查')
  await expect(send).toContainText(sid)
  await expect(send).toContainText('interacted')
  const activity = byOperation('agent_activity')
  await expect(activity).toContainText('/root/worker')
  await expect(activity.locator('pre')).toHaveCount(0)
  const wait = byOperation('wait_agent')
  await expect(wait).toContainText(child)
  await expect(wait).toContainText('completed')
  await page.getByRole('button', { name: 'Show span details' }).click()
  await wait.getByTitle('wait_agent', { exact: true }).click()
  await expect(page.getByRole('row').filter({ has: page.getByText('output', { exact: true }) })).toContainText(`"${child}": "completed"`)
  await page.getByTestId('trace-agent-view').click()
  await expect(page.getByTestId('trace-agent-pane')).toBeVisible()
  await expect(page).toHaveURL(new RegExp(child))
  await expect(page.locator('body')).not.toContainText('gAAAAAAAA')
  expect(errors).toEqual([])
})

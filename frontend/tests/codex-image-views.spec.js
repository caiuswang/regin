import { createHash, randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'
import { importCodexSample } from './helpers/codexRollout.js'

const turn = '01a2a8b1-44d9-7cd0-8896-57df1a928904'
const calls = [
  ['exec-edbcbf24-40b2-488a-895e-82dfc7951975', 'd5df7a8c8ac94c2b', 1798126834738],
  ['exec-41bd3cba-6155-41bf-8d3c-6cf9025ec334', '721ba9fd97ae4ef2', 1798126849195],
]
const prompts = [
  ['01a2a8b1-4c45-7403-82c7-9681dd9f834c', '查看会话页面', 1798126521413],
  ['01a2a8b3-a6c0-73b2-84eb-8fad53ab85d0', '调整展示', 1798126675657],
  ['01a2a8b4-48c8-7703-8e59-4f0f499e82fc', '调整左侧图标', 1798126717129],
]
const file = '/tmp/d461-preview.png'
const iso = ms => new Date(ms).toISOString()
const localStamp = ms => iso(ms - new Date(ms).getTimezoneOffset() * 60_000).slice(0, -1)

function rollout(sid) {
  const event = (ms, payload) => ({ timestamp: iso(ms), type: 'event_msg', payload })
  const completed = (ms, end, item) => event(end, { type: 'item_completed', thread_id: sid,
    turn_id: turn, started_at_ms: ms, completed_at_ms: end, item })
  return [
    { type: 'session_meta', timestamp: iso(prompts[0][2]), payload: { id: sid, cwd: '/tmp' } },
    event(prompts[0][2], { type: 'task_started', turn_id: turn }),
    ...prompts.map(([id, text, ms]) => completed(ms, ms, {
      type: 'UserMessage', id, content: [{ type: 'text', text }],
    })),
    ...calls.map(([id, , ms], i) => completed(ms, ms + (i === 0 ? 1 : 0),
      { type: 'ImageView', id, path: 'file://' + file })),
    event(1798126944738, { type: 'task_complete', turn_id: turn }),
  ]
}

test('test_codex_ended_image_views_in_turn', async ({ page }) => {
  const sid = randomUUID()
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/trace/sessions')
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const post = async (route, data) => {
    expect((await page.request.post('/api/' + route, {
      headers: { Authorization: 'Bearer ' + token }, data,
    })).ok()).toBeTruthy()
  }
  await post('session-spans', prompts.map(([id, text, ms]) => ({
    trace_id: sid, name: 'prompt',
    span_id: 'prompt-' + createHash('sha1').update([sid, id].join('\0')).digest('hex').slice(0, 13),
    start_time: localStamp(ms), attributes: { text, prompt_id: turn, agent_type: 'codex' },
  })))
  await post('session-spans', calls.map(([id, span_id, ms]) => ({
    trace_id: sid, span_id, parent_id: null, name: 'tool.view_image', status_code: 'OK',
    start_time: localStamp(ms), end_time: localStamp(ms + 1), attributes: { tool_name: 'view_image',
      agent_type: 'codex', tool_use_id: id, file_path: file, source_prompt_id: turn },
  })))
  importCodexSample(sid, () => rollout(sid))
  await post('session-spans', [{ trace_id: sid, span_id: 'end', name: 'session.end',
    start_time: localStamp(1798126944738), status_code: 'OK', attributes: {} }])
  await post('turn-usage', [{ trace_id: sid, turn_uuid: 'usage-last', turn_index: 1,
    timestamp: localStamp(1798126944738), input_tokens: 40, output_tokens: 8 }])
  await page.goto('/trace/sessions/' + sid)
  const feed = page.locator('.conversation-feed')
  const group = feed.locator('[data-span-id^="prompt-"]').filter({ hasText: prompts[2][1] }).locator('..')
  const footer = group.getByText('Turn usage', { exact: true })
  async function assertTurn() {
    await expect(footer).toBeVisible()
    for (const [, spanId] of calls) {
      const row = group.locator('.event-spine-row[data-span-id="' + spanId + '"]')
      await expect(row).toContainText('d461-preview.png')
      await expect(row.getByText('Completed', { exact: true })).toBeVisible()
      expect(await row.evaluate((el, usage) => !!(el.compareDocumentPosition(usage)
        & Node.DOCUMENT_POSITION_FOLLOWING), await footer.elementHandle())).toBe(true)
    }
    await expect(feed.getByText(/d461-preview\.png/)).toHaveCount(2)
    await expect(feed.locator('[data-run-state="running"]')).toHaveCount(0)
  }
  await assertTurn()
  await page.reload()
  await assertTurn()
  expect(errors).toEqual([])
})

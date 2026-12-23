import { randomUUID } from 'node:crypto'
import { test, expect } from './auth-fixture.js'

const turn = 'shared-turn'
const inputs = ['初始任务', '语法高亮', '新增文件空白', '目录树', '左侧空白说明', '带图长文件问题']
const timestamp = second => `2026-12-23T12:00:${String(second).padStart(2, '0')}`

function fixture() {
  const traceId = randomUUID()
  const span = (spanId, name, second, attributes = {}) => ({
    trace_id: traceId, span_id: spanId, name, start_time: timestamp(second),
    end_time: timestamp(second), status_code: 'OK', attributes: { is_test: true, ...attributes },
  })
  const prompt = (key, text, second, pending) => span(`prompt-${key}`, 'prompt', second, {
    text, prompt_id: turn, ...(pending ? { pending_span_id: pending } : {}),
  })
  const placeholder = (id, text, second) => ({
    ...span(id, 'prompt', second, { text, live_placeholder: true }), status_code: 'PENDING',
  })
  const command = span('codex-command-example', 'tool.Bash', 6, {
    tool_name: 'Bash', tool_use_id: 'example', command: 'pwd', codex_command: true,
    codex_command_thread_id: traceId, codex_command_turn_id: turn, source_prompt_id: turn,
    codex_command_live: true, codex_command_started: true, status: 'completed',
  })
  return { traceId, span, prompt, placeholder, command }
}

async function post(page, rows) {
  const response = await page.request.post('/api/session-spans', { data: rows })
  expect(response.ok()).toBeTruthy()
}

async function subtrees(page, traceId, ids) {
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const response = await page.request.get(`/api/sessions/${traceId}/subtrees?ids=${ids.join(',')}`, {
    headers: { Authorization: `Bearer ${token}` },
  })
  expect(response.ok()).toBeTruthy()
  return (await response.json()).subtrees
}

function cards(page) {
  return page.locator('[data-span-id^="prompt-"], [data-span-id^="promptlive-"]')
    .filter({ has: page.getByTestId('conversation-prompt-label') })
}

async function expectInputs(page, expected) {
  await expect(cards(page)).toHaveCount(expected.length)
  for (const [index, text] of expected.entries()) {
    await expect(cards(page).nth(index)).toContainText(text)
  }
  await expect(page.getByTestId('conversation-toc').locator('[title]').filter({
    hasText: new RegExp(`^${expected.join('$|^')}$`),
  })).toHaveText(expected)
}

test('test_codex_steer_six_inputs', async ({ page }) => {
  const { traceId, span, prompt, placeholder, command } = fixture()
  const rows = inputs.flatMap((text, index) => {
    const pending = `promptlive-${index}`
    const second = 1 + index * 5
    return [placeholder(pending, text, second), prompt(index, text, second + 1, pending)]
  })
  rows.at(-1).attributes.image_indices = [1]
  rows.unshift(span('start', 'session.start', 0, { agent_type: 'codex' }))
  rows.splice(3, 0, command)
  rows.push({ ...span('resp-last', 'assistant_response', 4, { text: '补齐回复' }), parent_id: 'prompt-5' })
  rows.push(span('end', 'session.end', 45))
  await post(page, rows)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto(`/trace/sessions/${traceId}`)
  await expectInputs(page, inputs)
  const tree = await subtrees(page, traceId, ['prompt-0', 'prompt-5'])
  expect(tree['prompt-0'].map(n => n.span_id)).toEqual([command.span_id])
  expect(tree['prompt-5'].map(n => n.span_id)).toEqual(['resp-last'])
  expect(errors).toEqual([])
})

test('test_codex_steer_live_handoff', async ({ page }) => {
  const { traceId, span, prompt, placeholder, command } = fixture()
  await post(page, [span('start', 'session.start', 0, { agent_type: 'codex' }), placeholder('promptlive-a', '初始任务', 1),
    prompt('a', '初始任务', 2, 'promptlive-a'), command])
  await page.goto(`/trace/sessions/${traceId}`)
  await expectInputs(page, ['初始任务'])
  await post(page, [placeholder('promptlive-b', '追加要求', 10)])
  const pending = cards(page).and(page.locator('[data-span-id="promptlive-b"]'))
  await expect(pending).toBeVisible()
  await expectInputs(page, ['初始任务', '追加要求'])
  await post(page, [prompt('b', '追加要求', 11, 'promptlive-b')])
  await expect(pending).toHaveCount(0)
  await expectInputs(page, ['初始任务', '追加要求'])
  await post(page, [prompt('c', '追加要求', 12)])
  await expectInputs(page, ['初始任务', '追加要求', '追加要求'])
  const tree = await subtrees(page, traceId, ['prompt-a', 'prompt-b', 'prompt-c'])
  expect(tree['prompt-a'].map(n => n.span_id)).toEqual([command.span_id])
  expect(tree['prompt-b']).toEqual([])
  expect(tree['prompt-c']).toEqual([])
})

test('test_codex_steer_page_consistency', async ({ page }) => {
  const { traceId, span, prompt, placeholder, command } = fixture()
  const late = span('codex-tool-late', 'tool.Bash', 18, {
    ...command.attributes, codex_command_live: false, codex_command_started: false,
  })
  await post(page, [
    span('start', 'session.start', 0, { agent_type: 'codex' }),
    placeholder('promptlive-a', '初始任务', 1), prompt('a', '初始任务', 2, 'promptlive-a'),
    command,
    placeholder('promptlive-b', '追加一', 10), prompt('b', '追加一', 12, 'promptlive-b'),
    placeholder('promptlive-c', '追加二', 11), prompt('c', '追加二', 12, 'promptlive-c'),
    late, span('end', 'session.end', 20),
  ])
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  let smallPage = true
  await page.route(`**/api/sessions/${traceId}/map?**`, async route => {
    const url = new URL(route.request().url())
    if (smallPage && url.searchParams.get('shallow') === '1') url.searchParams.set('limit', '1')
    await route.continue({ url: url.toString() })
  })
  await page.goto(`/trace/sessions/${traceId}`)
  await expectInputs(page, ['追加二'])
  const scroller = page.locator('[data-trace-scroller]')
  for (const expected of [['追加一', '追加二'], ['初始任务', '追加一', '追加二']]) {
    await scroller.evaluate(el => { el.scrollTop = 0 })
    await scroller.hover()
    await page.mouse.wheel(0, -800)
    await expectInputs(page, expected)
  }
  const tree = await subtrees(page, traceId, ['prompt-a', 'prompt-b', 'prompt-c'])
  expect(tree['prompt-a'].map(n => n.span_id)).toEqual([late.span_id])
  expect(tree['prompt-b']).toEqual([])
  expect(tree['prompt-c']).toEqual([])
  smallPage = false
  await page.reload()
  await expectInputs(page, ['初始任务', '追加一', '追加二'])
  expect(errors).toEqual([])
})

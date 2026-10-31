/**
 * Feature #193 §2 — placeholders are readable where a prompt is edited and
 * where it is previewed.
 */
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

const unique = (label) => `${label} ${Date.now()}-${Math.random().toString(36).slice(2, 7)}`

async function api(request, method, path, data) {
  const { token } = await (await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })).json()
  const res = await request[method](`${API_BASE}${path}`, {
    headers: { Authorization: `Bearer ${token}` }, data,
  })
  expect(res.ok(), `${method} ${path}: ${await res.text()}`).toBeTruthy()
  return res.json()
}

const zh = (page) => page.addInitScript(() => localStorage.setItem('regin_locale', 'zh-CN'))

function attached(segments) {
  const out = []
  for (const s of segments) {
    if (s.surface !== 'task-run-launch' && !out.includes(s.surface)) out.push(s.surface)
  }
  return out
}

test.use({ viewport: { width: 1280, height: 900 } })

test('test_placeholder_hover_shows_zh_description', async ({ page, request }) => {
  const created = await api(request, 'post', '/api/tasks', { title: unique('f193 hover') })
  const taskId = (created.task ?? created).id
  const preview = await api(request, 'get', `/api/tasks/${taskId}/prompt-preview`)
  const finish = preview.segments.find(s => s.surface === 'task-run-finish' && s.variable === 'finish_cmd')
  expect(finish, 'the finish block expands {{finish_cmd}}').toBeTruthy()
  const zhDescription = preview.catalog['task-run-finish'].variables.finish_cmd['zh-CN']
  expect(zhDescription).toMatch(/[一-鿿]/)

  await zh(page)
  await page.goto(`/tasks/${taskId}`)
  await page.getByTestId('launch-prompt').locator('summary').click()

  const blocks = page.getByTestId('prompt-block')
  await expect(blocks.first()).toBeVisible()
  const finishBlock = blocks.filter({ has: page.locator('[data-variable="finish_cmd"]') })
  await expect(finishBlock.getByTestId('prompt-block-head')).toContainText('完成指令')

  const mark = finishBlock.locator('[data-variable="finish_cmd"]').first()
  await expect(mark).not.toHaveCSS('background-color', 'rgba(0, 0, 0, 0)')
  await mark.hover()
  const tip = page.getByRole('tooltip')
  await expect(tip).toBeVisible()
  await expect(tip).toContainText('来自 {{finish_cmd}}')
  await expect(tip).toContainText(zhDescription)
  await page.mouse.move(0, 0)
  await expect(tip).toHaveCount(0)
  await mark.focus()
  await expect(tip).toContainText(zhDescription)
  await mark.blur()

  // Collapsing a block hides its text; the raw view is the same response.
  await finishBlock.getByTestId('prompt-block-head').click()
  await expect(finishBlock.locator('[data-variable]')).toHaveCount(0)
  await page.getByTestId('prompt-segments-raw-toggle').click()
  await expect(page.getByTestId('launch-prompt-text')).toHaveText(preview.prompt)
})

test('test_composer_lists_attached_blocks', async ({ page, request }) => {
  const feature = await api(request, 'post', '/api/features', { title: unique('f193 composer') })
  // The chips must match what the server says the composer's own draft
  // attaches — whatever project the dialog carried in.
  const drafted = () => page.waitForResponse(r => r.url().endsWith('/api/tasks/prompt-preview')
    && r.request().method() === 'POST')

  await zh(page)
  await page.goto('/tasks')
  let answered = drafted()
  await page.getByTestId('task-new').click()
  const bare = await (await answered).json()
  expect(attached(bare.segments)).not.toContain('task-run-feature')
  const dialog = page.getByTestId('task-composer')
  const blocks = dialog.getByTestId('composer-attached-block')
  await expect(dialog.getByTestId('composer-attached-blocks')).toContainText('运行时还会自动附加：')
  await expect(blocks).toHaveCount(attached(bare.segments).length)
  await expect(blocks.first()).toHaveAttribute('data-surface', attached(bare.segments)[0])

  const finishChip = blocks.and(page.locator('[data-surface="task-run-finish"]'))
  await expect(finishChip).toHaveText('完成指令')
  await finishChip.hover()
  await expect(page.getByRole('tooltip')).toBeVisible()
  await expect(page.getByRole('tooltip')).toContainText('agent 如何报告任务完成或失败')

  await page.keyboard.press('Escape')
  await page.goto(`/tasks?feature_id=${feature.id}`)
  await expect(page.getByTestId('tasks-scope-feature')).toContainText(feature.title)
  answered = drafted()
  await page.keyboard.press('c')
  await expect(page.getByTestId('task-composer-feature-chosen')).toContainText(`#${feature.id}`)
  let scoped = await (await answered).json()
  while (!attached(scoped.segments).includes('task-run-feature')) {
    scoped = await (await drafted()).json()
  }
  await expect(blocks).toHaveCount(attached(scoped.segments).length)
  await expect(blocks.and(page.locator('[data-surface="task-run-feature"]'))).toHaveText('Feature 上下文')

  await page.getByTestId('task-title').fill(unique('draft'))
  await dialog.getByTestId('composer-preview-full').click()
  const full = dialog.getByTestId('composer-full-preview')
  await expect(full.getByTestId('prompt-block').first()).toBeVisible()
  await full.getByTestId('prompt-segments-raw-toggle').click()
  await expect(full.getByTestId('launch-prompt-text')).toContainText('<task id>')
})

test('test_variable_panel_always_visible', async ({ page, request }) => {
  const template = (await api(request, 'get', '/api/prompt-templates/task-run-finish')).template
  const required = template.variables.find(v => v.required !== false)
  expect(required.descriptions['zh-CN']).toMatch(/[一-鿿]/)

  await zh(page)
  await page.goto('/prompt-templates?surface=task-run-finish')
  const panel = page.getByTestId('prompt-var-panel')
  await expect(panel).toBeVisible()
  const rows = panel.getByTestId('prompt-var-row')
  await expect(rows).toHaveCount(template.variables.length)

  const row = rows.and(page.locator(`[data-variable="${required.name}"]`))
  await expect(row).toContainText(`{{${required.name}}}`)
  await expect(row).toContainText('必填')
  await expect(row.getByTestId('prompt-var-desc')).toHaveText(required.descriptions['zh-CN'])
  if (required.example) await expect(row).toContainText(required.example)

  const body = page.locator('.skeleton-editor textarea')
  await body.fill('')
  await row.getByRole('button').click()
  await expect(body).toHaveValue(`{{${required.name}}}`)
})

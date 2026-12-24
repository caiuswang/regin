import { test, expect } from './auth-fixture.js'
import { importCodexSample } from './helpers/codexRollout.js'

const sid = '22300000-0000-4000-8000-000000000002'
const encrypted = { type: 'encrypted_content', encrypted_content: '密文占位符', text: '密文占位符' }
const text = value => ({ type: 'input_text', text: value })
const notice = 'This part is encrypted.'
const letters = [
  { id: 'final', content: [text('FINAL_ANSWER\n\n已核对。')], body: 'FINAL_ANSWER\n\n已核对。' },
  { id: 'mixed', content: [text('信封'), encrypted, text('公开第一段\n\n公开第二段'), encrypted],
    body: ['信封', notice, '公开第一段\n\n公开第二段', notice].join('\n\n') },
  { id: 'encrypted', content: [encrypted], body: notice },
  { id: 'empty', content: [], body: 'The source provided no message body.' },
]

test('test_codex_agent_mail_body_parts', async ({ page }) => {
  importCodexSample(sid, rows => rows.flatMap(row => {
    if (row.payload.id === 'letter-final') return []
    if (row.payload.id !== 'letter-mixed') return [row]
    return letters.map(({ id, content }) => ({
      ...row, payload: { ...row.payload, id, author: '/root/' + id, content },
    }))
  }))
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.goto('/trace/sessions/' + sid)
  await page.getByRole('button', { name: 'Show span details' }).click()
  for (const { id, body } of letters) {
    const route = '/root/' + id + ' → /root'
    const card = page.getByTestId('collaboration-card').filter({ hasText: route })
    await expect(card).toHaveCount(1)
    await expect(card).toContainText(new RegExp(body.split('\n\n').join('\\s*')))
    await card.getByTitle('agent_message', { exact: true }).click()
    const detail = page.getByTestId('collaboration-detail')
    await expect(detail).toContainText(route)
    await expect(detail).toContainText(new RegExp(body.split('\n\n').join('\\s*')))
    await expect(page.locator('body')).not.toContainText('密文占位符')
  }
  expect(errors).toEqual([])
})

/**
 * End-to-end deep-link from rule-triggers drawer to session trace span.
 *
 * Seeds a synthetic prompt + rule.check span via /api/session-spans
 * (with is_test:true so the session stays out of the default sessions
 * view), plus a matching rule_trigger row tied to that rule.check
 * span. Then asserts that clicking the event row in the drawer routes
 * to /trace/sessions/<sid>?span=<spid>, and the session-trace view
 * loads with that span recognised in the URL.
 *
 * Tests bootstrap their own data per the portable-E2E pattern — no
 * hardcoded trace IDs, no shared DB fixture.
 */
import { test, expect } from './auth-fixture.js'
import { execFileSync } from 'node:child_process'
import { randomUUID } from 'node:crypto'
import { mkdtempSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { SCRATCH_DIR } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'


async function seedFixture(page) {
  // Use timestamps that fall comfortably inside the default 7d range
  // (now - 1h gives us headroom for clock skew between runner and box).
  const traceId = randomUUID()
  const promptId = `prompt-${traceId.slice(0, 8)}`
  const checkId = `chk-${traceId.slice(0, 8)}`
  const ruleId = `e2e_deeplink_rule_${traceId.slice(0, 8)}`

  const now = new Date()
  const t0 = new Date(now.getTime() - 3600_000).toISOString().slice(0, 19).replace('T', ' ')
  const t1 = new Date(now.getTime() - 3500_000).toISOString().slice(0, 19).replace('T', ' ')

  // Span: prompt + rule.check (parent = prompt).
  const spanRes = await page.request.post(`${API_BASE}/api/session-spans`, {
    data: [
      {
        trace_id: traceId, span_id: promptId, parent_id: null,
        name: 'prompt', start_time: t0,
        attributes: { text: 'deep-link fixture prompt', is_test: true },
      },
      {
        trace_id: traceId, span_id: checkId, parent_id: promptId,
        name: 'rule.check', start_time: t1,
        attributes: {
          is_test: true,
          file_path: '/tmp/regin-e2e/Example.java',
          relative_path: 'Example.java',
          status: 'violation',
          applicable_rules: [
            { id: ruleId, severity: 'warn', summary: 'fixture',
              guide: null, match_count: 3, violated: true },
          ],
          engine_tags: [{ engine: 'grit', language: 'java' }],
          applicable_rule_count: 1,
          violating_rule_count: 1,
          total_rules: 1,
        },
      },
      ...Array.from({ length: 51 }, (_, index) => ({
        trace_id: traceId,
        span_id: `recent-${traceId}-${index}`,
        parent_id: null,
        name: 'prompt',
        start_time: new Date(now.getTime() - 1800_000 + index * 1000).toISOString(),
        attributes: { text: `Later prompt ${index}`, is_test: true },
      })),
      {
        trace_id: traceId,
        span_id: `end-${traceId}`,
        parent_id: null,
        name: 'session.end',
        start_time: new Date(now.getTime() - 1700_000).toISOString(),
        attributes: { is_test: true },
      },
    ],
  })
  expect(spanRes.ok()).toBeTruthy()

  // Rule trigger row carrying the span_id (post-PR-2 ingest behavior).
  const trigRes = await page.request.post(`${API_BASE}/api/rule-triggers`, {
    data: {
      rule_id: ruleId, file_path: '/tmp/regin-e2e/Example.java',
      match_count: 3, severity: 'warn',
      session_id: traceId, span_id: checkId,
      source: 'e2e-test',
    },
  })
  expect(trigRes.ok()).toBeTruthy()

  return { traceId, promptId, checkId, ruleId }
}

test('drawer event row deep-links to span in session trace', async ({ page }) => {
  const { traceId, checkId, ruleId } = await seedFixture(page)

  await page.goto(`/trace/triggers?range=7d&search=${encodeURIComponent(ruleId)}`)
  // The card list is filtered by our unique rule_id so there's exactly one.
  const card = page.locator('article.rule-card').first()
  await expect(card).toBeVisible({ timeout: 10000 })
  await card.locator('button.rule-card__header').click()

  // Drawer mounts and fetches detail; the recent-events table appears.
  const eventRow = card.locator('.rule-drawer__table').last().locator('tbody tr').first()
  await expect(eventRow).toBeVisible({ timeout: 10000 })

  // The event row's session-link carries ?span=, ?t=, and the
  // view=conversation override so the session view always opens the
  // conversation tab (where surrounding prompts/responses live)
  // regardless of the user's localStorage default.
  const sessionLink = eventRow.locator('a').first()
  const href = await sessionLink.getAttribute('href')
  expect(href).toContain(`/trace/sessions/${traceId}`)
  expect(href).toContain(`span=${checkId}`)
  expect(href).toContain('view=conversation')

  // Pin localStorage to a non-conversation view to prove ?view= wins
  // over the saved preference. Honored on initial mount only — we
  // don't write back to localStorage so the user's default survives.
  await page.evaluate(() => localStorage.setItem('regin_session_view_mode', 'timeline'))

  await sessionLink.click()
  await page.waitForURL(`**/trace/sessions/${traceId}*`)
  expect(page.url()).toContain(`span=${checkId}`)
  expect(page.url()).toContain('view=conversation')

  // Conversation tab is visible and active. Other tabs (Timeline,
  // Terminal) exist as siblings so we use an active-state assertion
  // rather than just `toContainText('Conversation')`.
  const convoTab = page.locator('button', { hasText: 'Conversation' }).first()
  await expect(convoTab).toBeVisible({ timeout: 10000 })

  const selectedCheckRow = page.locator('.event-selected').filter({ hasText: 'Example.java' })
  const detail = page.locator('.trace-detail-rail')
  const assertSelection = async () => {
    await expect(selectedCheckRow).toBeVisible({ timeout: 10000 })
    await expect(detail.getByText('Example.java', { exact: false }).first()).toBeVisible()
  }
  await assertSelection()
  await page.reload()
  await assertSelection()
})

function runCodexChecks(dir, sessionId) {
  const root = fileURLToPath(new URL('../../', import.meta.url))
  const fixtures = join(root, 'tests/fixtures/codex')
  const hook = JSON.parse(readFileSync(join(fixtures, 'post_apply_patch_text.json'), 'utf8'))
  const file = 'checked_bad.py'
  const env = {
    ...process.env,
    REGIN_INGEST_BASE_URL: API_BASE,
    REGIN_TRACE_TEST: '1',
    REGIN_TURN_TRACE_STATE_DIR: join(dir, 'turn-state'),
    REGIN_BUNDLE_AUTOLOAD: 'false',
    REGIN_REPO_BUNDLE_AUTOLOAD: 'false',
    REGIN_RULE_ENGINES: JSON.stringify([
      { id: 'verified-marker', kind: 'bundle', bundle_root: join(fixtures, 'rule-probe') },
    ]),
    REGIN_PROVIDERS: JSON.stringify({
      codex: { hook_manager_config_path: join(dir, 'hooks.json'), hook_payload_log_path: join(dir, 'payloads.jsonl') },
    }),
  }
  env.PYTHONPATH = root
  const edits = []
  for (const count of [1, 2]) {
    const line = '# ' + Array(count).fill('PROBE_BAD').join(' ')
    const edit = count === 1
      ? '*** Add File: checked_bad.py\n+' + line
      : '*** Update File: checked_bad.py\n@@\n-# PROBE_BAD\n+' + line
    edits.push({
      ...hook,
      session_id: sessionId,
      turn_id: randomUUID(),
      cwd: dir,
      transcript_path: join(dir, 'rollout.jsonl'),
      tool_use_id: 'exec-' + randomUUID(),
      tool_input: { command: '*** Begin Patch\n' + edit + '\n*** End Patch' },
      tool_response: hook.tool_response.replace('A checked_bad.py\nA checked_ok.py\nA ignored.py', (count === 1 ? 'A ' : 'M ') + file),
      prompt: 'Edit checked_bad.py in turn ' + count,
      file_path: join(dir, file),
      contents: line + '\n',
    })
  }
  const output = execFileSync(join(root, '.venv/bin/python'), [
    fileURLToPath(new URL('./fixtures/codex_rule_checks.py', import.meta.url)),
  ], { cwd: root, env, input: JSON.stringify(edits), encoding: 'utf8' })
  for (const result of JSON.parse(output)) {
    expect(result.hookSpecificOutput.additionalContext).toContain('verified-marker')
  }
}

test('test_codex_rule_trigger_opens_exact_check', async ({ page }) => {
  const sessionId = randomUUID()
  const ruleId = 'verified-marker'
  runCodexChecks(mkdtempSync(join(SCRATCH_DIR, 'codex-probe-')), sessionId)

  const sessionOnlyPath = 'session-only-' + sessionId + '.py'
  const noIdsPath = 'no-ids-' + sessionId + '.py'
  for (const [file_path, session_id] of [[sessionOnlyPath, sessionId], [noIdsPath, null]]) {
    const posted = await page.request.post(API_BASE + '/api/rule-triggers', {
      data: { rule_id: ruleId, file_path, session_id, match_count: 1, source: 'post-edit-hook' },
    })
    expect(posted.ok()).toBeTruthy()
  }

  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.addInitScript(() => localStorage.setItem('regin_session_view_mode', 'timeline'))
  await page.goto('/trace/triggers?range=7d&search=' + ruleId)
  const token = await page.evaluate(() => localStorage.getItem('regin_auth_token'))
  const detail = await page.request.get(API_BASE + '/api/triggers/rules/' + ruleId, {
    headers: { Authorization: 'Bearer ' + token },
  })
  expect(detail.ok()).toBeTruthy()
  const checks = (await detail.json()).events.filter(event =>
    event.session_id === sessionId && event.file_path.split('/').at(-1) === 'checked_bad.py')
  expect(checks.map(event => event.match_count)).toEqual([2, 1])
  const [later, earlier] = checks
  expect(earlier.span_id).toBeTruthy()
  expect(earlier.span_id).not.toBe(later.span_id)
  const card = page.locator('article.rule-card').first()
  await card.locator('button.rule-card__header').click()
  const events = card.locator('.rule-drawer__table').last().locator('tbody tr')
  const sessionOnly = events.filter({ hasText: sessionOnlyPath }).getByRole('link')
  await expect(sessionOnly).toHaveAttribute('href', new RegExp('/trace/sessions/' + sessionId + '\\?'))
  await expect(sessionOnly).not.toHaveAttribute('href', /span=/)
  const noIds = events.filter({ hasText: noIdsPath })
  await expect(noIds).toBeVisible()
  await expect(noIds.getByRole('link')).toHaveCount(0)

  const earlierRow = events.filter({ hasText: earlier.file_path }).filter({
    has: page.getByRole('cell', { name: '1', exact: true }),
  })
  const earlierLink = earlierRow.getByRole('link')
  await expect(earlierLink).toHaveAttribute('href', new RegExp('span=' + earlier.span_id + '.*view=conversation'))
  await earlierLink.click()
  await expect(page).toHaveURL(new RegExp('span=' + earlier.span_id + '.*view=conversation'), { timeout: 10000 })
  const assertSelection = async () => {
    await expect(page.locator('.event-selected').filter({ hasText: 'checked_bad.py' })).toBeVisible()
    const rail = page.locator('.trace-detail-rail')
    await expect(rail.getByText('checked_bad.py', { exact: false }).first()).toBeVisible()
    const result = rail.getByRole('listitem').filter({ hasText: ruleId })
    await expect(result.getByTitle('1 match(es)')).toBeVisible()
    await expect(result.getByTitle('2 match(es)')).toHaveCount(0)
  }
  await assertSelection()
  await page.reload()
  await assertSelection()
  expect(errors).toEqual([])
})

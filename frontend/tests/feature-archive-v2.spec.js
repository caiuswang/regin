/**
 * The archive flow from the Features list (F200 R4), against the suite's real
 * server: the row menu opens the three-pane dialog, a running run holds it,
 * stopping the run lets "Abandon and archive" settle the rest, the second
 * step packs the feature to disk, and the session page then shows the
 * package and restores it in place.
 *
 * The rows are seeded through the library rather than stubbed: what blocks,
 * what cascades and what goes cold are server rules, and a stub would assert
 * the dialog against a preview the server might never send.
 */
import { execFileSync } from 'node:child_process'
import { resolve } from 'node:path'
import { test, expect } from './auth-fixture.js'
import { TEST_USER } from '../e2e-env.js'
import { API_BASE } from './helpers/api-base.js'

const ROOT = resolve(import.meta.dirname, '../..')

function seed(tag) {
  const out = execFileSync(resolve(ROOT, '.venv/bin/python'), ['-c', `
import json
from sqlmodel import text
from lib.defects import store as defects
from lib.features import events, store
from lib.orm import SessionLocal

tag = ${JSON.stringify(tag)}
sid = f"{tag}-session"
feature = store.create(f"{tag} building", origin="native")
events.append(feature.id, events.BUILD_STARTED, declared_by=events.OPERATOR)
with SessionLocal() as s:
    def one(sql, **b):
        return s.execute(text(sql).bindparams(**b)).scalar()
    idea = one("INSERT INTO agent_tasks (title, status, source, feature_id)"
               " VALUES (:t, 'idea', 'test', :f) RETURNING id", t=f"{tag} idea", f=feature.id)
    running = one("INSERT INTO agent_tasks (title, status, source, feature_id)"
                  " VALUES (:t, 'running', 'test', :f) RETURNING id", t=f"{tag} running", f=feature.id)
    run = one("INSERT INTO agent_task_runs (task_id, trace_id, attempt, status, started_at)"
              " VALUES (:k, :t, 1, 'running', '2026-09-01 10:00:00') RETURNING id", k=running, t=sid)
    # The agent's own row, with no process behind it: Stop settles it the way
    # it settles any SDK run whose agent is gone.
    s.execute(text("INSERT INTO agent_runs (trace_id, status) VALUES (:t, 'running')").bindparams(t=sid))
    s.execute(text("INSERT INTO sessions (trace_id, title, started_at, last_seen, status, is_test)"
                   " VALUES (:t, :ti, '2026-09-01 10:00:00', '2026-09-01 10:05:00', 'active', 0)"
                   ).bindparams(t=sid, ti=f"{tag} session"))
    for i in range(3):
        s.execute(text("INSERT INTO session_spans (trace_id, span_id, name, start_time, end_time, attributes)"
                       " VALUES (:t, :s, 'tool.Read', '2026-09-01 10:00:0' || :i, '2026-09-01 10:00:0' || :i, '{}')"
                       ).bindparams(t=sid, s=f"{sid}-s{i}", i=str(i)))
    s.commit()
defect = defects.record(f"{tag} open defect", feature_id=feature.id)
print(json.dumps({"fid": feature.id, "idea": idea, "running": running, "run": run,
                  "defect": defect.id, "sid": sid}))
`], { cwd: ROOT, encoding: 'utf8' })
  return JSON.parse(out.trim().split('\n').pop())
}

async function apiClient(request) {
  const login = await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })
  const { token } = await login.json()
  const headers = { Authorization: `Bearer ${token}` }
  return {
    post: async (path, data) => request.post(`${API_BASE}/api${path}`, { headers, data }),
    get: async (path) => (await request.get(`${API_BASE}/api${path}`, { headers })).json(),
  }
}

test('test_feature_archive_ui_flow_v2', async ({ page }) => {
  const tag = `archv2${Date.now()}`
  const w = seed(tag)
  const api = await apiClient(page.request)
  const errors = []
  page.on('pageerror', e => errors.push(e.message))

  // The row menu, not the feature page, opens the dialog.
  await page.goto(`/features?q=${tag}`)
  await page.getByTestId(`feature-menu-${w.fid}`).click()
  await page.getByTestId(`feature-menu-archive-${w.fid}`).click()
  const dialog = page.getByTestId('feature-archive-dialog')

  const abandonPane = dialog.getByTestId('archive-pane-abandon')
  const settlePane = dialog.getByTestId('archive-pane-settle')
  const manualPane = dialog.getByTestId('archive-pane-manual')
  await expect(abandonPane).toContainText('stage is building')
  await expect(settlePane.getByTestId(`archive-blocker-task-${w.idea}`)).toBeVisible()
  await expect(settlePane.getByTestId(`archive-blocker-defect-${w.defect}`)).toBeVisible()
  // The run's session is still open and only this feature owns it, so the
  // cascade ends it too — which is what lets it go cold afterwards.
  await expect(settlePane.getByTestId(`archive-blocker-session-${w.sid}`)).toBeVisible()
  await expect(settlePane.locator('li')).toHaveCount(3)
  // The running task and its run are one thing to stop: one row.
  await expect(manualPane.locator('li')).toHaveCount(1)
  await expect(manualPane.getByTestId(`archive-blocker-task-${w.running}`)).toContainText(`run of task ${w.running} is running`)
  const confirm = dialog.getByTestId('feature-archive-confirm')
  await expect(confirm).toHaveText('Abandon and archive')
  await expect(confirm).toBeDisabled()

  // Stop the run, recheck: the manual pane empties and the session, still
  // open, joins what the archive settles.
  const stop = await api.post(`/tasks/${w.running}/stop`)
  expect(stop.ok(), `stop → ${stop.status()}`).toBeTruthy()
  await expect.poll(async () => (await api.get(`/features/${w.fid}/archive-preview`)).blockers.length).toBe(0)
  await dialog.getByTestId('feature-archive-recheck').click()
  await expect(manualPane.locator('li')).toHaveCount(0)
  await expect(confirm).toBeEnabled()

  // Unchecking a settle item holds the submit: the cascade is all or none.
  const ideaBox = settlePane.getByTestId(`archive-settle-task-${w.idea}`).locator('input')
  await ideaBox.uncheck()
  await expect(confirm).toBeDisabled()
  await ideaBox.check()
  await confirm.click()

  const cold = dialog.getByTestId('cold-archive-step')
  await expect(cold.getByTestId('cold-archive-estimate')).toContainText('1 sessions go cold')
  const ledger = await api.get(`/features/${w.fid}`)
  expect(ledger.archive_state).toBe('archived')
  expect(ledger.stage.stage).toBe('abandoned')

  await cold.getByTestId('cold-archive-confirm').click()
  const path = await cold.getByTestId('cold-archive-path').textContent()
  expect(path).toMatch(/\.regin\.zip$/)
  await cold.getByTestId('cold-archive-close').click()
  await expect(dialog).toHaveCount(0)

  // The session page shows the package instead of a load failure, and
  // restoring reloads the trace in place.
  await page.goto(`/trace/sessions/${w.sid}`)
  const coldPane = page.getByTestId('trace-cold')
  await expect(coldPane.getByTestId('trace-cold-path')).toContainText(path.trim())
  await expect(page.getByTestId('trace-load-error')).toHaveCount(0)
  await coldPane.getByTestId('trace-cold-restore').click()
  await expect(coldPane).toHaveCount(0)
  await expect(page.locator('.trace-detail-root')).toBeVisible()
  await expect(page).toHaveURL(new RegExp(`/trace/sessions/${w.sid}$`))
  expect((await api.get('/archive/packages')).packages.find(p => path.trim().endsWith(p.path))?.restored_at).toBeTruthy()
  expect(errors).toEqual([])
})

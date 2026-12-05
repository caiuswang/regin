import { test, expect } from './auth-fixture.js'
import { API_BASE } from './helpers/api-base.js'
import { BASELINE_TRACE } from './helpers/fixtures.js'
import { registerFixtureRepo } from './helpers/fixtureRepo.js'
import { contentOverflow } from './helpers/overflow.js'
import { TEST_USER } from '../e2e-env.js'

for (const width of [1440, 390]) {
  test(`test_f217_core_has_no_active_discussion_surface (${width}px)`, async ({ page, request, playwright }) => {
    await page.setViewportSize({ width, height: 900 })
    const project = await registerFixtureRepo(playwright, 'f217-core-', () => {})
    const login = await request.post(`${API_BASE}/api/auth/login`, { data: TEST_USER })
    const { token } = await login.json()
    const created = await request.post(`${API_BASE}/api/features`, {
      headers: { Authorization: `Bearer ${token}` },
      data: { title: 'F217', project_id: project },
    })
    expect(created.ok(), await created.text()).toBeTruthy()
    const feature = await created.json()
    const discussionRequests = []
    const errors = []
    page.on('request', req => {
      const path = new URL(req.url()).pathname
      if (/^\/api\/(?:extensions\/[^/]+\/)?discussions(?:\/|$)/.test(path)) discussionRequests.push(path)
    })
    page.on('pageerror', error => errors.push(error.message))
    page.on('console', entry => {
      if (entry.type() === 'error') errors.push(entry.text())
    })
    await page.route('**/api/agent-runs/launch-options', route => route.fulfill({
      json: { enabled: true, terminal_available: true, cwds: [] },
    }))

    await page.goto(`/features/${feature.id}`)
    await expect(page.getByTestId('feature-overview')).toBeVisible()
    await expect(page.getByTestId('feature-overview').getByTestId('new-session-open')).toHaveCount(0)
    await expect(page.locator('a[href^="/discussions"]')).toHaveCount(0)

    await page.goto(`/trace/sessions/${BASELINE_TRACE}`)
    await page.getByTestId('new-session-open').click()
    const kinds = page.getByTestId('live-launch-kind')
    await expect(kinds.getByRole('radio')).toHaveCount(2)
    await expect(kinds.getByText('SDK run', { exact: true })).toBeVisible()
    await expect(kinds.getByText('Terminal', { exact: true })).toBeVisible()
    await expect(page.getByTestId('live-launch-resume-open')).toBeVisible()
    await expect(page.getByTestId('discussion-panel-toggle')).toHaveCount(0)
    const geometry = await contentOverflow(page)
    expect(geometry.scrollWidth, JSON.stringify(geometry)).toBeLessThanOrEqual(geometry.clientWidth + 1)

    await page.goto(`/x/notebook/workspace?project=${project}&discussion=legacy`)
    await expect(page.getByTestId('extension-page')).toBeVisible()
    for (const route of ['/discussions', `/discussions/${BASELINE_TRACE}`]) {
      await page.goto(route)
      await expect(page.getByRole('heading', { name: 'Page not found', exact: true })).toBeVisible()
    }

    expect(discussionRequests).toEqual([])
    expect(errors).toEqual([])
  })
}

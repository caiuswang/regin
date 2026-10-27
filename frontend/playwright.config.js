import { defineConfig, devices } from '@playwright/test'

import { join } from 'node:path'
import { API_BASE, API_PORT, SCRATCH_DIR, VITE_PORT, applyScratchEnv } from './e2e-env.js'

// At module scope, so the runner AND every worker process (each of which
// re-imports this config) inherit the scratch paths — specs that shell out to
// `.venv/bin/python` write through the same redirect as the server.
applyScratchEnv()

export default defineConfig({
  testDir: './tests',
  // node:test files, run by `npm run test:unit`; Playwright's default
  // testMatch would import them too and their TAP output corrupts `--list`.
  testIgnore: /[\\/]tests[\\/]unit[\\/]/,
  globalTeardown: './global-teardown.js',
  // Tests within a file run concurrently too, not just across files: measured
  // 3.2m -> 1.4m over the whole suite, with the same set of failures. A file
  // whose tests genuinely share state says so itself with
  // `test.describe.configure({ mode: 'serial' })` — see import-conflict.spec.js,
  // which shares one pattern slug and one directory on disk.
  fullyParallel: true,
  timeout: 30000,
  // The suite has a pool of load-dependent flakes (pass in isolation, fail
  // under full parallel load — see session-header-collapse:166, sidebar-
  // collapse, trace-agent-pane). One retry keeps a run's verdict about the
  // code under test, and the first failure records a full trace, so every
  // flake occurrence becomes openable evidence (`npx playwright show-trace`)
  // instead of a reproduce-under-load chore. Flaky tests still surface — the
  // report marks them "flaky", never silently green.
  retries: 1,
  use: {
    baseURL: `http://localhost:${VITE_PORT}`,
    headless: true,
    trace: 'on-first-retry',
  },
  // `reuseExistingServer: false`, and both ports off the dev stack's: the
  // suite must own its server, because that server owns the database. Reusing
  // whatever was listening is how ~70 specs came to write into the developer's
  // real `db/regin.db`.
  webServer: [
    {
      command: 'node scripts/e2e-server.mjs',
      port: API_PORT,
      reuseExistingServer: false,
      // Provisions a fresh DB (`regin init` + a seeded admin) before serving.
      timeout: 60000,
    },
    {
      command: `npx vite --port ${VITE_PORT}`,
      port: VITE_PORT,
      reuseExistingServer: false,
      timeout: 30000,
      // The dep pre-bundle cache is per-vite-process state: sharing the dev
      // server's node_modules/.vite lets this server re-optimize under it, and
      // the dev page then loads @tiptap/vue-3 against a second copy of Vue.
      env: { REGIN_API_TARGET: API_BASE, REGIN_VITE_CACHE_DIR: join(SCRATCH_DIR, 'vite') },
    },
  ],
  projects: [
    { name: 'chromium', use: { browserName: 'chromium' } },
    { name: 'mobile', testMatch: /responsive\.spec\.js$/, use: { ...devices['iPhone SE'] } },
    { name: 'tablet', testMatch: /responsive\.spec\.js$/, use: { ...devices['iPad (gen 7)'] } },
    // A pipeline theme may change how the shell looks, never what it does, so
    // the shell's behaviour suites run again with the pixel theme stored.
    {
      name: 'pixel',
      testMatch: /(pipeline-(?!theme-)[\w-]+|tasks-[\w-]+|responsive|f180-feature-rows)\.spec\.js$/,
      use: { browserName: 'chromium', pipelineTheme: 'pixel' },
    },
  ],
})

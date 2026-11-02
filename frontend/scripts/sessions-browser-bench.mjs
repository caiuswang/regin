#!/usr/bin/env node
// Browser timings for the sessions read path, driven by
// `tests/perf/sessions_browser_bench.py`, which serves the fixed bench dataset
// and passes the server's address. Prints one JSON object on stdout.
//
//   list_first_readable    navigation → first session row visible
//   detail_first_readable  navigation → first timeline row visible (big session)
//   detail_expand          click the first expand toggle → its children rendered
//
// Cold: a fresh browser context (no HTTP cache, no SPA state) and the server's
// projection cache + pooled connections reset before each sample. Warm: one
// context, one untimed priming pass, then the same navigation repeated.
import { chromium } from '@playwright/test'

function arg(name, fallback) {
  const i = process.argv.indexOf(`--${name}`)
  return i > -1 ? process.argv[i + 1] : fallback
}

const base = arg('base')
const token = arg('token')
const big = arg('big')
const runs = Number(arg('runs', '30'))
const user = { id: 1, username: 'bench', role: 'admin' }
const TIMEOUT = 60_000

async function newContext(browser) {
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
  await context.addInitScript(({ token, user }) => {
    localStorage.setItem('regin_auth_token', token)
    localStorage.setItem('regin_auth_user', JSON.stringify(user))
    localStorage.setItem('regin_locale', 'en')
    // The list defaults to Today, and the fixed dataset is dated in the past:
    // `all` is also the unwindowed list the server bench measures.
    localStorage.setItem('regin_sessions_range', 'all')
  }, { token, user })
  return context
}

async function coldServer() {
  const res = await fetch(`${base}/__bench/cold`, { method: 'POST' })
  if (!res.ok) throw new Error(`cold reset → ${res.status}`)
}

async function listFirst(page) {
  const t0 = Date.now()
  await page.goto(`${base}/trace/sessions`, { waitUntil: 'commit' })
  await page.locator('.srow').first().waitFor({ state: 'visible', timeout: TIMEOUT })
  return Date.now() - t0
}

async function detailFirst(page) {
  const t0 = Date.now()
  await page.goto(`${base}/trace/sessions/${big}?view=timeline`, { waitUntil: 'commit' })
  await page.locator('[data-testid="spine-row"]').first().waitFor({ state: 'visible', timeout: TIMEOUT })
  return Date.now() - t0
}

async function detailExpand(page) {
  await detailFirst(page)
  const toggle = page.locator('[data-testid="spine-toggle"]').first()
  await toggle.waitFor({ state: 'visible', timeout: TIMEOUT })
  const rows = page.locator('[data-testid="spine-row"]')
  const before = await rows.count()
  const t0 = Date.now()
  await toggle.click()
  await page.waitForFunction(
    (n) => document.querySelectorAll('[data-testid="spine-row"]').length > n,
    before, { timeout: TIMEOUT })
  return Date.now() - t0
}

const SCENARIOS = {
  list_first_readable: listFirst,
  detail_first_readable: detailFirst,
  detail_expand: detailExpand,
}

function summary(values) {
  const sorted = [...values].sort((a, b) => a - b)
  const at = (q) => sorted[Math.min(sorted.length - 1, Math.floor(q * sorted.length))]
  const mean = values.reduce((a, b) => a + b, 0) / values.length
  return { n: values.length, p50: at(0.5), p95: at(0.95), mean: Math.round(mean * 100) / 100 }
}

// A selector that never appears is a page in some other state (a login
// redirect, an empty filter): keep a picture of it, or the timeout says nothing.
async function sampled(page, fn) {
  try {
    return await fn(page)
  } catch (e) {
    const shot = `/tmp/sessions-browser-bench-failure.png`
    await page.screenshot({ path: shot, fullPage: true }).catch(() => {})
    process.stderr.write(`failed at ${page.url()} — screenshot ${shot}\n`)
    throw e
  }
}

async function cold(browser, fn) {
  const out = []
  for (let i = 0; i < runs; i++) {
    await coldServer()
    const context = await newContext(browser)
    out.push(await sampled(await context.newPage(), fn))
    await context.close()
  }
  return summary(out)
}

async function warm(browser, fn) {
  const context = await newContext(browser)
  const page = await context.newPage()
  await sampled(page, fn)
  const out = []
  for (let i = 0; i < runs; i++) out.push(await sampled(page, fn))
  await context.close()
  return summary(out)
}

const browser = await chromium.launch()
const result = {}
try {
  for (const [name, fn] of Object.entries(SCENARIOS)) {
    result[name] = { cold: await cold(browser, fn), warm: await warm(browser, fn) }
    process.stderr.write(`${name.padEnd(24)} cold p95 ${result[name].cold.p95}ms  warm p95 ${result[name].warm.p95}ms\n`)
  }
} finally {
  await browser.close()
}
process.stdout.write(JSON.stringify(result) + '\n')

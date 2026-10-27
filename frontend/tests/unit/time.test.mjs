// Feature #183 S2 — utils/time.js is the single, locale-following formatter.
import { test, beforeEach } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createReginI18n } from '../../src/i18n/instance.js'
import { bindFormatter } from '../../src/i18n/active.js'
import { datetimeFormats } from '../../src/i18n/formats.js'
import { money, num, percent } from '../../src/utils/ledgerFormat.js'
import { AGO_COMPACT, AGO_SESSION, fmtAge, fmtAgo, fmtDate, fmtDuration, localDay, localStamp } from '../../src/utils/time.js'

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const SRC = path.join(FRONTEND, 'src')

function readLocale(loc) {
  const dir = path.join(SRC, 'locales', loc)
  return Object.fromEntries(fs.readdirSync(dir).filter(f => f.endsWith('.json'))
    .map(f => [f.replace(/\.json$/, ''), JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))]))
}

const i18n = createReginI18n({ messages: { en: readLocale('en'), 'zh-CN': readLocale('zh-CN') } })
bindFormatter(i18n.global)
const use = loc => { i18n.global.locale.value = loc }
beforeEach(() => use('en'))

function walk(dir, out = []) {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const p = path.join(dir, entry.name)
    if (entry.isDirectory()) walk(p, out)
    else if (/\.(js|mjs|vue|ts)$/.test(entry.name)) out.push(p)
  }
  return out
}

const NOW = Date.parse('2026-10-27T09:05:00Z')
const MIN = 60_000

test('test_fmt_ago_is_single_localized_implementation', () => {
  const at = new Date(NOW - 3 * MIN)
  assert.equal(fmtAgo(at, { now: NOW }), '3 minutes ago')
  use('zh-CN')
  assert.equal(fmtAgo(at, { now: NOW }), '3分钟前')

  const retired = /\b(fmtRelativeAge|elapsedLabel)\b|(?<![\w.$])ago\(|export\s+function\s+ago\b/
  const offenders = walk(SRC).filter(f => retired.test(fs.readFileSync(f, 'utf8')))
  assert.deepEqual(offenders.map(f => path.relative(SRC, f)), [])
  const ageImpls = walk(SRC).filter(f => /function\s+fmtAgo\b/.test(fs.readFileSync(f, 'utf8')))
  assert.deepEqual(ageImpls.map(f => path.relative(SRC, f)), ['utils/time.js'])
  const durationImpls = walk(SRC).filter(f => /function\s+(fmtDuration|duration|_duration)\b/.test(fs.readFileSync(f, 'utf8')))
  assert.deepEqual(durationImpls.map(f => path.relative(SRC, f)), ['utils/time.js'])
})

test('test_no_hardcoded_en_locale_tags_outside_i18n_dir', () => {
  const hits = walk(SRC)
    .filter(f => !f.startsWith(path.join(SRC, 'i18n') + path.sep))
    .filter(f => /['"`]en-(US|GB)['"`]/.test(fs.readFileSync(f, 'utf8')))
  assert.deepEqual(hits.map(f => path.relative(SRC, f)), [])
})

test('test_dates_follow_locale', () => {
  const ts = '2026-10-27T09:05:00Z'
  for (const loc of ['en', 'zh-CN']) {
    use(loc)
    const want = new Intl.DateTimeFormat(loc, datetimeFormats[loc].short).format(new Date(ts))
    assert.equal(fmtDate(ts, 'short'), want)
  }
})

// The en strings existing Playwright specs assert (local-day, sessions-list,
// task-notification-report, live-screen-status, pipeline-theme-scope,
// pipeline-redesign-shell) and the shapes of the deleted implementations.
test('test_existing_e2e_assertions_unchanged', () => {
  assert.equal(money(1284.6), '$1,284.60')
  assert.equal(money(null), 'none declared')
  assert.equal(i18n.global.n(412, 'usd_whole'), '$412')
  assert.equal(percent(1, 8), '12.5%')
  assert.equal(num(1234567), '1,234,567')
  assert.equal(fmtAge(60 * MIN, AGO_SESSION), '1h ago')
  assert.equal(fmtAge(2 * 60 * MIN, AGO_SESSION), '2h ago')
  assert.equal(fmtDate(new Date(2026, 8, 1, 20, 30), 'stamp'), 'Sep 1, 20:30')
  assert.equal(fmtDate(new Date(2026, 8, 1, 20, 30), 'day'), 'Sep 1')

  const zoneless = '2026-10-27 09:05:00'
  const local = new Date(Date.parse(zoneless.replace(' ', 'T') + 'Z'))
  assert.equal(localDay(zoneless), new Intl.DateTimeFormat('en-US', { month: 'short', day: 'numeric' }).format(local))
  assert.match(localStamp(zoneless), /^[A-Z][a-z]{2} \d{1,2}, \d\d:\d\d$/)
  assert.equal(localDay(null), '—')

  assert.equal(fmtAgo(new Date(NOW - 3 * MIN), { now: NOW, style: 'narrow' }), '3m ago')
  assert.equal(fmtAge(60 * MIN, { style: 'narrow' }), '1h ago')
  assert.equal(fmtAge(45_000, { style: 'narrow', seconds: true }), '45s ago')
  assert.equal(fmtAge(20_000), 'just now')
  assert.equal(fmtAge(-5), 'just now')
  assert.equal(fmtAge(null, { empty: '-' }), '-')
  assert.equal(fmtAgo(NOW - 2 * 60 * MIN, { now: NOW, ...AGO_COMPACT }), '2h')
  assert.equal(fmtAgo(null, AGO_COMPACT), '—')
  assert.equal(fmtAge(45 * 24 * 60 * MIN, { style: 'narrow' }), '1mo ago')
  assert.match(fmtAgo(NOW - 9 * 24 * 60 * MIN, { now: NOW, style: 'narrow', dateAfterDays: 7 }), /^\d{4}-\d\d-\d\d$/)

  assert.equal(fmtDuration(450), '450ms')
  assert.equal(fmtDuration(1500), '1.5s')
  assert.equal(fmtDuration(15_000), '15s')
  assert.equal(fmtDuration(200_000), '3m20s')
  assert.equal(fmtDuration(334_000), '5m34s')
  assert.equal(fmtDuration(0), '')
  assert.equal(fmtDuration(93_784_000, 'units'), '1d2h3m4s')
  assert.equal(fmtDuration(3_600_000, 'units'), '1h')
  assert.equal(fmtDuration(0, 'units'), '-')
  assert.equal(fmtDuration(3_900_000, 'clock'), '1h 05m')
  assert.equal(fmtDuration(185_000, 'clock'), '3m 05s')
  assert.equal(fmtDuration(400, 'clock'), '0m 00s')
  assert.equal(fmtDuration(null, 'clock'), '—')
  assert.equal(fmtDuration(45_000, 'elapsed'), '45s')
  assert.equal(fmtDuration(489_000, 'elapsed'), '8m09s')
  assert.equal(fmtDuration(3_900_000, 'elapsed'), '1h05m')
  assert.equal(fmtDuration(0, 'elapsed'), '0s')
})

test('ages and durations render in zh-CN', () => {
  use('zh-CN')
  assert.equal(fmtAge(20_000), '刚刚')
  assert.equal(fmtAge(2 * 60 * MIN, AGO_COMPACT), '2小时')
  assert.equal(fmtDuration(185_000, 'clock'), '3分钟 05秒')
  assert.equal(fmtDuration(1500), '1.5秒')
})

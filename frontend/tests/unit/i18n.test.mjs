// Feature #183 S1 — locale resolution, fallback, plurals, the i18n-check gate,
// and the lazy-loaded locale chunk.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import os from 'node:os'
import path from 'node:path'
import { spawnSync } from 'node:child_process'
import { fileURLToPath } from 'node:url'
import { resolveLocale, isSupportedLocale } from '../../src/i18n/locales.js'
import { createReginI18n, translateOr } from '../../src/i18n/instance.js'
import { endedReasonLabel } from '../../src/utils/endedReason.js'

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const LOCALES = path.join(FRONTEND, 'src/locales')
const CHECK = path.join(FRONTEND, 'scripts/i18n-check.mjs')

function readLocale(loc) {
  const dir = path.join(LOCALES, loc)
  return Object.fromEntries(fs.readdirSync(dir).filter(f => f.endsWith('.json'))
    .map(f => [f.replace(/\.json$/, ''), JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))]))
}

function bothLocales(zh = readLocale('zh-CN')) {
  return { en: readLocale('en'), 'zh-CN': zh }
}

test('resolveLocale: stored > first browser language (primary subtag) > en', () => {
  assert.equal(resolveLocale({ stored: null, languages: ['fr-FR', 'de'] }), 'en')
  assert.equal(resolveLocale({ stored: null, languages: ['zh-TW', 'en-US'] }), 'zh-CN')
  assert.equal(resolveLocale({ stored: 'en', languages: ['zh-CN'] }), 'en')
  assert.equal(resolveLocale({ stored: 'klingon', languages: ['en-US'] }), 'en')
  assert.equal(resolveLocale({ stored: 'zh-CN', languages: [] }), 'zh-CN')
  assert.equal(resolveLocale({}), 'en')
  assert.equal(isSupportedLocale('klingon'), false)
})

test('test_missing_key_falls_back_to_en_never_raw_key', () => {
  const zh = readLocale('zh-CN')
  delete zh.shell.nav.links.settings
  const { t } = createReginI18n({ locale: 'zh-CN', messages: bothLocales(zh) }).global
  assert.equal(t('shell.nav.links.settings'), 'Settings')
  assert.equal(t('shell.nav.links.inbox'), '收件箱')
})

test('test_plural_forms_per_locale', () => {
  const messages = bothLocales()
  messages.en.common.items = 'no items | one item | {n} items'
  messages['zh-CN'].common.items = '{n} 项'
  const g = createReginI18n({ locale: 'en', messages }).global
  assert.deepEqual([0, 1, 5].map(n => g.t('common.items', n)), ['no items', 'one item', '5 items'])
  g.locale.value = 'zh-CN'
  assert.deepEqual([0, 1, 5].map(n => g.t('common.items', n)), ['0 项', '1 项', '5 项'])
})

test('settings labels: stable key wins, server label otherwise', () => {
  const g = createReginI18n({ locale: 'zh-CN', messages: bothLocales() }).global
  assert.equal(translateOr(g, 'shell.settings_fields.tasks.output_language', 'Output language'), '输出语言')
  assert.equal(translateOr(g, 'shell.settings_fields.tasks.made_up', 'Made-up field'), 'Made-up field')
})

test('settings descriptions and warnings translate; escaped literals render verbatim', () => {
  const g = createReginI18n({ locale: 'zh-CN', messages: bothLocales() }).global
  assert.match(translateOr(g, 'shell.settings_field_descriptions.agent_memory.inject_max_chars', 'x'), /^渲染后的 <recalled_experience> 块/)
  assert.equal(g.t('shell.settings_warnings.gating_inert_skips_callback', { mode: 'acceptEdits' }),
    "已配置门控但不会生效：permission_mode='acceptEdits' 会跳过权限回调，因此什么都不会被门控。")
  g.locale.value = 'en'
  assert.match(g.t('shell.settings_field_descriptions.agent_messages.telegram_bot_token'), /^Token from @BotFather\./)
})

test('ended reasons: known vocabulary translates, error text falls through', () => {
  const g = createReginI18n({ locale: 'zh-CN', messages: bothLocales() }).global
  assert.equal(endedReasonLabel(g, 'ended after the turn'), '回合结束后关闭')
  assert.equal(endedReasonLabel(g, 'server restarted'), '服务器已重启')
  assert.equal(endedReasonLabel(g, 'connect failed: ECONNREFUSED'), 'connect failed: ECONNREFUSED')
  assert.equal(endedReasonLabel(g, ''), '')
})

// A minimal frontend tree the checker can be pointed at.
function fixture({ en = { common: { save: 'Save' } }, zh = { common: { save: '保存' } }, files = {} } = {}) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 'i18n-check-'))
  for (const [loc, areas] of [['en', en], ['zh-CN', zh]]) {
    fs.mkdirSync(path.join(root, 'src/locales', loc), { recursive: true })
    for (const [area, body] of Object.entries(areas)) {
      fs.writeFileSync(path.join(root, 'src/locales', loc, `${area}.json`), JSON.stringify(body))
    }
  }
  for (const [rel, text] of Object.entries(files)) {
    fs.mkdirSync(path.dirname(path.join(root, 'src', rel)), { recursive: true })
    fs.writeFileSync(path.join(root, 'src', rel), text)
  }
  return root
}

const MISMATCH = { en: { common: { save: 'Save', cancel: 'Cancel' } }, zh: { common: { save: '保存' } } }

function runCheck(root) {
  return spawnSync(process.execPath, [CHECK, '--root', root], { encoding: 'utf8' })
}

test('i18n-check passes on the real tree', () => {
  const r = runCheck(FRONTEND)
  assert.equal(r.status, 0, r.stderr)
})

test('test_i18n_check_fails_on_key_set_mismatch', () => {
  const r = runCheck(fixture(MISMATCH))
  assert.notEqual(r.status, 0)
  assert.match(r.stderr, /locales\/zh-CN\/common\.json: missing key common\.cancel/)
})

test('test_i18n_check_fails_on_unknown_key_reference', () => {
  const root = fixture({
    files: { 'components/Thing.vue': "<script setup>\nconst x = 1\n</script>\n<template><p>{{ t('common.nonexistent') }}</p></template>\n" },
  })
  const r = runCheck(root)
  assert.notEqual(r.status, 0)
  assert.match(r.stderr, /src\/components\/Thing\.vue:4: unknown key common\.nonexistent/)
})

test('test_i18n_check_fails_on_raw_text_in_migrated_area', () => {
  const root = fixture({
    files: { 'views/SettingsView.vue': "<template>\n  <div>\n    <p>{{ t('common.save') }}</p>\n    <p>Hello</p>\n  </div>\n</template>\n" },
  })
  const r = runCheck(root)
  assert.notEqual(r.status, 0)
  assert.match(r.stderr, /src\/views\/SettingsView\.vue:4: raw text "Hello"/)
})

test('test_i18n_check_unused_key_is_error', () => {
  const root = fixture({
    en: { common: { save: 'Save', orphan: 'Orphan' } },
    zh: { common: { save: '保存', orphan: '孤儿' } },
    files: { 'components/Thing.vue': "<template><p>{{ t('common.save') }}</p></template>\n" },
  })
  const r = runCheck(root)
  assert.notEqual(r.status, 0)
  assert.match(r.stderr, /unused key common\.orphan/)
  assert.doesNotMatch(r.stderr, /unused key common\.save/)
})

test('test_build_runs_i18n_check', () => {
  const pkg = JSON.parse(fs.readFileSync(path.join(FRONTEND, 'package.json'), 'utf8'))
  assert.match(pkg.scripts.prebuild, /i18n:check/)
  const r = spawnSync('npm', ['run', 'build'], {
    cwd: FRONTEND, encoding: 'utf8', env: { ...process.env, I18N_CHECK_ROOT: fixture(MISMATCH) },
  })
  assert.notEqual(r.status, 0)
  assert.match(r.stderr, /missing key common\.cancel/)
  // The check failed before vite started, so nothing was bundled.
  assert.doesNotMatch(r.stdout, /vite v\d|building/i)
})

test('test_non_default_locale_is_lazy_loaded', () => {
  const out = fs.mkdtempSync(path.join(os.tmpdir(), 'i18n-dist-'))
  const r = spawnSync(path.join(FRONTEND, 'node_modules/.bin/vite'), ['build', '--outDir', out, '--emptyOutDir'],
    { cwd: FRONTEND, encoding: 'utf8' })
  assert.equal(r.status, 0, r.stderr)
  const assets = fs.readdirSync(path.join(out, 'assets')).filter(a => a.endsWith('.js'))
  const read = a => fs.readFileSync(path.join(out, 'assets', a), 'utf8')
  const zhSample = readLocale('zh-CN').shell.nav.links.inbox
  const enSample = readLocale('en').shell.login.tagline
  // zh-CN text lives only in its own lazy chunks; en rides with the app code.
  const withZh = assets.filter(a => read(a).includes(zhSample))
  assert.ok(withZh.length > 0, 'no chunk carries zh-CN text')
  assert.ok(withZh.every(a => a.startsWith('locale-zh-CN-')), `zh-CN text outside its chunk: ${withZh}`)
  assert.ok(assets.some(a => !a.startsWith('locale-') && read(a).includes(enSample)), 'en not bundled with the app')
  const zhChunks = assets.filter(a => a.startsWith('locale-zh-CN-'))
  assert.deepEqual(zhChunks.map(a => a.replace(/-[\w-]{8}\.js$/, '')).sort(),
    Object.keys(readLocale('zh-CN')).map(area => `locale-zh-CN-${area}`).sort())
  // Nothing in index.html preloads a locale chunk.
  assert.doesNotMatch(fs.readFileSync(path.join(out, 'index.html'), 'utf8'), /locale-zh-CN/)
})

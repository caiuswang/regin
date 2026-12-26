import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { bindFormatter } from '../../src/i18n/active.js'
import { createReginI18n } from '../../src/i18n/instance.js'
import { agentTypeLabel, agentTypeTone } from '../../src/utils/sessionRowFormat.js'

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const LOCALES = path.join(FRONTEND, 'src/locales')

function readLocale(loc) {
  const dir = path.join(LOCALES, loc)
  return Object.fromEntries(
    fs.readdirSync(dir)
      .filter(f => f.endsWith('.json'))
      .map(f => [f.replace(/\.json$/, ''), JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))]),
  )
}

test('agy session row tone and localized labels', () => {
  const messages = { en: readLocale('en'), 'zh-CN': readLocale('zh-CN') }
  const g = createReginI18n({ locale: 'en', messages }).global
  bindFormatter(g)

  assert.equal(agentTypeTone({ agent_kind: 'agy' }), 'agy')
  assert.equal(agentTypeLabel({ agent_kind: 'agy' }), 'Antigravity session')

  g.locale.value = 'zh-CN'
  assert.equal(agentTypeLabel({ agent_kind: 'agy' }), 'Antigravity 会话')
})

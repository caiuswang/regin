import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { bindFormatter } from '../../src/i18n/active.js'
import { createReginI18n } from '../../src/i18n/instance.js'
import { fullLabel, rowParts, toolRowTextClass } from '../../src/utils/traceFormatters.js'
import { rendersInConversation } from '../../src/components/conversation/dispatch.js'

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

test('harness.api_error renders the provider error as a red conversation row', () => {
  const messages = { en: readLocale('en'), 'zh-CN': readLocale('zh-CN') }
  bindFormatter(createReginI18n({ locale: 'en', messages }).global)

  const span = {
    name: 'harness.api_error',
    status_code: 'ERROR',
    attributes: { label: 'RESOURCE_EXHAUSTED (code 429): Individual quota reached.' },
  }
  assert.equal(rendersInConversation(span), true)
  assert.equal(fullLabel(span), 'RESOURCE_EXHAUSTED (code 429): Individual quota reached.')
  assert.deepEqual(rowParts(span), {
    title: 'API error',
    subject: 'RESOURCE_EXHAUSTED (code 429): Individual quota reached.',
  })
  assert.equal(toolRowTextClass(span), 'text-red-600')
})

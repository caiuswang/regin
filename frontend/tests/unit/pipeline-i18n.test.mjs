// Feature #183 S3 — the pipeline area: next_step worded client-side by kind,
// and the area's templates under the raw-text gate.
import { test } from 'node:test'
import assert from 'node:assert/strict'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { createReginI18n } from '../../src/i18n/instance.js'
import { nextStepLabel } from '../../src/utils/nextStep.js'
import { runCheck, underRawText } from '../../scripts/i18n-check.mjs'

const FRONTEND = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..')
const SRC = path.join(FRONTEND, 'src')
const LOCALES = path.join(SRC, 'locales')

function readLocale(loc) {
  const dir = path.join(LOCALES, loc)
  return Object.fromEntries(fs.readdirSync(dir).filter(f => f.endsWith('.json'))
    .map(f => [f.replace(/\.json$/, ''), JSON.parse(fs.readFileSync(path.join(dir, f), 'utf8'))]))
}

function composer(locale, zh = readLocale('zh-CN')) {
  return createReginI18n({ locale, messages: { en: readLocale('en'), 'zh-CN': zh } }).global
}

// The labels lib/features/next_step.py writes, with the params it sends.
const SERVER_STEPS = [
  { kind: 'write_spec', label: 'Write the spec', params: {} },
  { kind: 'slice', label: 'Transcribe 3 slices', params: { count: 3 } },
  { kind: 'slice', label: 'Transcribe 1 slice', params: { count: 1 } },
  { kind: 'slice', label: 'Slice the spec — no_acceptance', params: { variant: 'refused', reason: 'no_acceptance' } },
  { kind: 'arm_slices', label: 'Arm 2 slices', params: { count: 2 } },
  { kind: 'run', label: 'Run the next task', params: {} },
  { kind: 'watch', label: 'A task is running — watch it', params: {} },
  { kind: 'resolve_defects', label: '1 open defect block a clean ship', params: { count: 1 } },
  { kind: 'resolve_defects', label: '4 open defects block a clean ship', params: { count: 4 } },
  { kind: 'ship', label: 'Ready to ship', params: {} },
  { kind: 'reopen', label: '1 blamed defect — reopen to fix', params: { count: 1 } },
  { kind: 'reopen', label: 'Abandoned — reopen to return to spec', params: { variant: 'abandoned' } },
]

test('test_next_step_carries_params_for_client_translation', () => {
  const en = composer('en')
  for (const step of SERVER_STEPS) assert.equal(nextStepLabel(en, step), step.label)

  const transcribe = SERVER_STEPS[1]
  assert.equal(nextStepLabel(composer('zh-CN'), transcribe), '转录 3 个切片')

  const zh = readLocale('zh-CN')
  delete zh.pipeline.next_step.slice
  assert.equal(nextStepLabel(composer('zh-CN', zh), transcribe), 'Transcribe 3 slices')
  // A payload without params (pre-params server, or a stub) keeps the server's text.
  assert.equal(nextStepLabel(composer('zh-CN'), { kind: 'reopen', label: '2 blamed defects — reopen to fix' }),
    '2 blamed defects — reopen to fix')
  assert.equal(nextStepLabel(composer('zh-CN'), { kind: 'reopen', label: 'x', params: {} }), 'x')
  // A kind no locale knows is the server's text, not a raw key.
  assert.equal(nextStepLabel(composer('zh-CN'), { kind: 'later', label: 'Later', params: {} }), 'Later')
})

const S3_DIRS = ['components/pipeline/', 'components/tasks/', 'components/projects/', 'pipeline/']
const S3_VIEWS = ['PipelineView', 'FeaturesView', 'FeatureLedgerView', 'TasksView', 'TaskDetailView',
  'DefectsView', 'DefectDetailView', 'PlansView', 'PlanDetailView', 'ProjectStagesView']
  .map(v => `views/${v}.vue`)

function vueFilesUnder(rel) {
  return fs.readdirSync(path.join(SRC, rel), { recursive: true })
    .filter(f => f.endsWith('.vue')).map(f => path.posix.join(rel, f.split(path.sep).join('/')))
}

test('test_pipeline_area_has_no_raw_text', () => {
  for (const p of [...S3_DIRS, ...S3_VIEWS]) assert.ok(underRawText(p), `${p} is not under the raw-text gate`)
  assert.ok(S3_DIRS.flatMap(vueFilesUnder).length > 90)

  const { errors } = runCheck(FRONTEND)
  assert.deepEqual(errors, [])
  assert.match(readLocale('zh-CN').pipeline.pipeline_view.title, /[一-鿿]/)
})

const S5_DIRS = ['components/memory/', 'components/topics/']
const S5_VIEWS = ['PatternsView', 'PatternDetailView', 'RulesView', 'RuleDetailView', 'SkillsView',
  'SkillDetailView', 'SkillReadsView', 'PromptTemplatesView', 'MemoryView', 'RepoTopicsView', 'LibraryView']
  .map(v => `views/${v}.vue`)

test('test_guidance_area_has_no_raw_text', () => {
  for (const p of [...S5_DIRS, ...S5_VIEWS]) assert.ok(underRawText(p), `${p} is not under the raw-text gate`)
  assert.ok(S5_DIRS.flatMap(vueFilesUnder).length > 35)

  const { errors } = runCheck(FRONTEND)
  assert.deepEqual(errors, [])
  assert.match(readLocale('zh-CN').guidance.library_view.title, /[一-鿿]/)
})

const S6_VIEWS = ['OverviewView', 'ReposView', 'RepoDetailView', 'FilesView', 'AuditView', 'IngestErrorsView',
  'PayloadLogView', 'SchemaDriftView', 'TriggersView', 'TriggersRawView', 'RevisionCompareView', 'DesignSystemView']
  .map(v => `views/${v}.vue`)

function allVueFiles() {
  return vueFilesUnder('.').map(f => f.replace(/^\.\//, ''))
}

test('test_misc_area_has_no_raw_text', () => {
  const files = allVueFiles()
  assert.ok(files.length > 400)
  for (const f of files) assert.ok(underRawText(f), `${f} is not under the raw-text gate`)
  for (const v of S6_VIEWS) assert.ok(files.includes(v), `${v} missing`)

  const { errors } = runCheck(FRONTEND)
  assert.deepEqual(errors, [])
  const zh = readLocale('zh-CN')
  assert.match(zh.pipeline.pipeline_view.title, /[一-鿿]/)
  assert.match(zh.misc.repos_view.title, /[一-鿿]/)
})

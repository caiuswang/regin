#!/usr/bin/env node
// i18n consistency gate, run before every `npm run build`:
//   1. every locale has exactly en's area files and key sets (I2),
//   2. no message value carries HTML (I9),
//   3. every key literal referenced from src/ exists in en (I2) — unused en
//      keys are reported as warnings,
//   4. no raw English text in the template of a migrated file (R2).
// `--root <dir>` (or I18N_CHECK_ROOT) points it at another frontend tree; the
// unit tests use that to check fixtures.
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import { parse } from 'vue/compiler-sfc'

const SOURCE_LOCALE = 'en'

// Paths under src/ whose templates are migrated — grows one slice at a time.
// An entry ending in `/` covers every .vue below that directory.
export const RAW_TEXT_PATHS = [
  'components/AppLayout.vue',
  'components/AppSidebar.vue',
  'components/LocaleSwitcher.vue',
  'components/SettingsApiKeys.vue',
  'components/SettingsBlock.vue',
  'components/SettingsHookInstallers.vue',
  'components/SettingsProviders.vue',
  'components/SettingsRuleTriggers.vue',
  'views/LoginView.vue',
  'views/NotFoundView.vue',
  'views/SettingsView.vue',
  'views/UsersView.vue',
  'views/InboxView.vue',
  'components/pipeline/',
  'components/tasks/',
  'components/projects/',
  'components/features/FeatureNextStep.vue',
  'pipeline/',
  'views/PipelineView.vue',
  'views/FeaturesView.vue',
  'views/FeatureLedgerView.vue',
  'views/TasksView.vue',
  'views/TaskDetailView.vue',
  'views/DefectsView.vue',
  'views/DefectDetailView.vue',
  'views/PlansView.vue',
  'views/PlanDetailView.vue',
  'views/ProjectStagesView.vue',
  'components/conversation/',
  'components/trace/',
  'components/sessions/',
  'components/live/',
  'components/McpCallDetail.vue',
  'components/SessionConversationView.vue',
  'components/SessionMessagesView.vue',
  'components/SessionTags.vue',
  'components/SessionTerminalLog.vue',
  'components/SessionTimelineSpine.vue',
  'components/SessionTraceHeader.vue',
  'components/SessionTurnsSidebar.vue',
  'components/TraceAgentPane.vue',
  'components/TraceAgentRoster.vue',
  'components/TraceAgentsPopover.vue',
  'components/TraceConversationRegion.vue',
  'components/TraceOverviewStrip.vue',
  'components/TraceProjectChip.vue',
  'components/TraceQueuedPrompts.vue',
  'components/TraceScopeBar.vue',
  'components/TraceScopeIdentity.vue',
  'components/TraceSessionRail.vue',
  'components/TraceSpendLeaderboard.vue',
  'components/TraceSpendPanel.vue',
  'components/TraceViewModeMenu.vue',
  'components/TraceVitalsStrip.vue',
  'views/SessionsView.vue',
  'views/SessionTraceView.vue',
  'views/TraceView.vue',
  'views/LiveSessionView.vue',
  'views/TerminalPageView.vue',
  'views/MCPCallsView.vue',
  'components/memory/',
  'components/topics/',
  'components/Breadcrumb.vue',
  'components/ChannelRow.vue',
  'components/PageControls.vue',
  'components/PatternContentEditor.vue',
  'components/PatternCreateForm.vue',
  'components/PatternDescriptionEditor.vue',
  'components/PatternFolderImportModal.vue',
  'components/PatternProjectsPicker.vue',
  'components/PatternRulesPanel.vue',
  'components/PatternTagPanel.vue',
  'components/PatternTagsEditor.vue',
  'components/PromptBody.vue',
  'components/PromptCategoryBar.vue',
  'components/PromptFragmentEditor.vue',
  'components/PromptSkeletonEditor.vue',
  'components/PromptSkeletonsPanel.vue',
  'components/PromptTemplatesPanel.vue',
  'components/SkillRoiTable.vue',
  'components/SurfaceAgentPicker.vue',
  'components/markdown/MermaidDiagram.vue',
  'components/ui/ClampedText.vue',
  'views/PatternsView.vue',
  'views/PatternDetailView.vue',
  'views/RulesView.vue',
  'views/RuleDetailView.vue',
  'views/SkillsView.vue',
  'views/SkillDetailView.vue',
  'views/SkillReadsView.vue',
  'views/PromptTemplatesView.vue',
  'views/MemoryView.vue',
  'views/RepoTopicsView.vue',
  'views/LibraryView.vue',
]

// Attributes whose static value is read by a person.
const TEXT_ATTRS = new Set(['placeholder', 'title', 'aria-label', 'alt', 'label', 'header'])
// Elements whose text is code or a keystroke, never prose.
const VERBATIM_TAGS = new Set(['code', 'kbd', 'pre'])
// Literal text that is a name, not language.
const ALLOWED_TEXT = new Set(['regin', 'r', '⌘K', 'Linear', 'Claude', 'Kimi', 'Telegram', 'Lark', 'Feishu', 'JSON'])

function flatten(obj, prefix = '', out = {}) {
  for (const [k, v] of Object.entries(obj)) {
    const key = prefix ? `${prefix}.${k}` : k
    if (v && typeof v === 'object') flatten(v, key, out)
    else out[key] = v
  }
  return out
}

function readJson(file, errors) {
  try {
    return JSON.parse(fs.readFileSync(file, 'utf8'))
  } catch (e) {
    errors.push(`${file}: invalid JSON — ${e.message}`)
    return {}
  }
}

function listDir(dir) {
  return fs.existsSync(dir) ? fs.readdirSync(dir) : []
}

function loadLocales(localesDir, errors) {
  const locales = {}
  for (const loc of listDir(localesDir)) {
    const dir = path.join(localesDir, loc)
    if (!fs.statSync(dir).isDirectory()) continue
    locales[loc] = {}
    for (const f of listDir(dir).filter(n => n.endsWith('.json'))) {
      const area = f.replace(/\.json$/, '')
      locales[loc][area] = flatten(readJson(path.join(dir, f), errors), area)
    }
  }
  return locales
}

function checkKeySets(locales, errors) {
  const source = locales[SOURCE_LOCALE] || {}
  for (const [loc, areas] of Object.entries(locales)) {
    if (loc === SOURCE_LOCALE) continue
    for (const area of Object.keys(source)) {
      if (!areas[area]) { errors.push(`locales/${loc}/${area}.json: missing file (en has it)`); continue }
      const have = areas[area]
      for (const k of Object.keys(source[area])) {
        if (!(k in have)) errors.push(`locales/${loc}/${area}.json: missing key ${k}`)
      }
      for (const k of Object.keys(have)) {
        if (!(k in source[area])) errors.push(`locales/${loc}/${area}.json: extra key ${k} (not in en)`)
      }
    }
    for (const area of Object.keys(areas)) {
      if (!source[area]) errors.push(`locales/${loc}/${area}.json: extra file (en has none)`)
    }
  }
}

function checkValues(locales, errors) {
  for (const [loc, areas] of Object.entries(locales)) {
    for (const [area, keys] of Object.entries(areas)) {
      for (const [k, v] of Object.entries(keys)) {
        if (typeof v !== 'string') errors.push(`locales/${loc}/${area}.json: ${k} is not a string`)
        else if (/<\/?[a-zA-Z][^>]*>/.test(v)) errors.push(`locales/${loc}/${area}.json: ${k} contains HTML`)
      }
    }
  }
}

function walkSources(dir, out = []) {
  for (const name of listDir(dir)) {
    const full = path.join(dir, name)
    if (fs.statSync(full).isDirectory()) {
      if (name !== 'locales') walkSources(full, out)
    } else if (/\.(vue|js|mjs)$/.test(name)) {
      out.push(full)
    }
  }
  return out
}

function lineOf(text, index) {
  return text.slice(0, index).split('\n').length
}

function checkReferences(srcDir, locales, errors, warnings) {
  const enKeys = new Set(Object.values(locales[SOURCE_LOCALE] || {}).flatMap(a => Object.keys(a)))
  const areas = Object.keys(locales[SOURCE_LOCALE] || {})
  if (!areas.length) return
  const areaAlt = areas.join('|')
  const staticRef = new RegExp(`(['"\`])((?:${areaAlt})(?:\\.[a-z0-9_]+)+)\\1`, 'g')
  const dynamicRef = new RegExp(`\`((?:${areaAlt})\\.[a-z0-9_.]*)\\$\\{`, 'g')
  const used = new Set()
  const prefixes = []
  for (const file of walkSources(srcDir)) {
    const text = fs.readFileSync(file, 'utf8')
    const rel = path.relative(srcDir, file)
    for (const m of text.matchAll(staticRef)) {
      const key = m[2]
      if (/\.(js|json|vue|mjs|css)$/.test(key)) continue
      // A bound template attribute holds an expression: `:key="shell.task_id"`
      // reads a variable that happens to be named like an area.
      if (/(?:^|\s)(?::|@|v-)[\w.:-]*=$/.test(text.slice(Math.max(0, m.index - 40), m.index))) continue
      used.add(key)
      if (!enKeys.has(key)) errors.push(`src/${rel}:${lineOf(text, m.index)}: unknown key ${key}`)
    }
    for (const m of text.matchAll(dynamicRef)) prefixes.push(m[1])
  }
  for (const key of enKeys) {
    if (used.has(key) || prefixes.some(p => key.startsWith(p))) continue
    warnings.push(`unused key ${key}`)
  }
}

function hasProse(text) {
  const t = text.replace(/\s+/g, ' ').trim()
  if (!t || ALLOWED_TEXT.has(t)) return false
  return /[A-Za-z]{2,}/.test(t)
}

function walkTemplate(node, visit, inVerbatim = false) {
  visit(node, inVerbatim)
  const verbatim = inVerbatim || (node.type === 1 && VERBATIM_TAGS.has(node.tag))
  for (const child of node.children || []) walkTemplate(child, visit, verbatim)
}

function expandRawPaths(srcDir, rawPaths) {
  return rawPaths.flatMap(rel => {
    if (!rel.endsWith('/')) return [rel]
    const dir = path.join(srcDir, rel)
    return walkSources(dir).filter(f => f.endsWith('.vue'))
      .map(f => path.relative(srcDir, f).split(path.sep).join('/'))
  })
}

function checkRawText(srcDir, rawPaths, errors) {
  for (const rel of expandRawPaths(srcDir, rawPaths)) {
    const file = path.join(srcDir, rel)
    if (!fs.existsSync(file) || !rel.endsWith('.vue')) continue
    const source = fs.readFileSync(file, 'utf8')
    const { descriptor } = parse(source, { filename: file })
    if (!descriptor.template?.ast) continue
    walkTemplate(descriptor.template.ast, (node, inVerbatim) => {
      if (node.type === 2 && !inVerbatim && hasProse(node.content)) {
        errors.push(`src/${rel}:${node.loc.start.line}: raw text "${node.content.trim().slice(0, 60)}"`)
      }
      if (node.type !== 1) return
      for (const prop of node.props || []) {
        if (prop.type === 6 && TEXT_ATTRS.has(prop.name) && prop.value && hasProse(prop.value.content)) {
          errors.push(`src/${rel}:${prop.loc.start.line}: raw ${prop.name}="${prop.value.content.slice(0, 60)}"`)
        }
      }
    })
  }
}

export function runCheck(root, { rawPaths = RAW_TEXT_PATHS } = {}) {
  const srcDir = path.join(root, 'src')
  const errors = []
  const warnings = []
  const locales = loadLocales(path.join(srcDir, 'locales'), errors)
  if (!locales[SOURCE_LOCALE]) errors.push('src/locales/en: missing source locale')
  checkKeySets(locales, errors)
  checkValues(locales, errors)
  checkReferences(srcDir, locales, errors, warnings)
  checkRawText(srcDir, rawPaths, errors)
  return { errors, warnings }
}

function main() {
  const argIdx = process.argv.indexOf('--root')
  const here = path.dirname(fileURLToPath(import.meta.url))
  const root = argIdx > -1 ? process.argv[argIdx + 1]
    : (process.env.I18N_CHECK_ROOT || path.resolve(here, '..'))
  const { errors, warnings } = runCheck(path.resolve(root))
  if (warnings.length) console.warn(`i18n-check: ${warnings.length} warning(s)\n  ${warnings.join('\n  ')}`)
  if (errors.length) {
    console.error(`i18n-check: ${errors.length} error(s)\n  ${errors.join('\n  ')}`)
    process.exit(1)
  }
  console.log('i18n-check: OK')
}

if (process.argv[1] && fileURLToPath(import.meta.url) === path.resolve(process.argv[1])) main()

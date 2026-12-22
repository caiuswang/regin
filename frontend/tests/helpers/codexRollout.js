import { execFileSync } from 'node:child_process'
import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join, resolve } from 'node:path'

const root = resolve(import.meta.dirname, '../../..')
const source = join(root, 'tests/fixtures/codex/message_coverage.jsonl')
const sampleId = '10000000-0000-4000-8000-000000000001'

export function codexSample(sid) {
  return readFileSync(source, 'utf8').replaceAll(sampleId, sid).trim().split('\n').map(line => JSON.parse(line))
}

export function importCodexSample(sid, transform = rows => rows) {
  const home = mkdtempSync(join(process.env.REGIN_DATA_DIR, 'codex-'))
  try {
    const day = join(home, '.codex/sessions/2026/01/01')
    mkdirSync(day, { recursive: true })
    const rows = transform(codexSample(sid))
    const path = join(day, `rollout-2026-01-01T00-00-00-${sid}.jsonl`)
    writeFileSync(path, rows.map(row => JSON.stringify(row)).join('\n') + '\n')
    return execFileSync(join(root, '.venv/bin/python'), [
      'cli/regin.py', 'trace', 'import-transcripts', '--provider', 'codex', '--session', sid,
    ], {
      cwd: root,
      env: { ...process.env, HOME: home, REGIN_TURN_TRACE_STATE_DIR: join(process.env.REGIN_DATA_DIR, 'codex-seen', sid) },
      encoding: 'utf8',
    })
  } finally {
    rmSync(home, { recursive: true, force: true })
  }
}

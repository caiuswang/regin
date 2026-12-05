import { test } from 'node:test'
import assert from 'node:assert/strict'
import { resolveSessionReference } from '../../src/components/files/source.js'

const SID = 'trace-415'
const CWD = '/tmp/codex-worktree'

test('test_codex_artifact_links_resolve_local_paths_and_line_anchors', () => {
  assert.deepEqual(resolveSessionReference('docs/report.md:12-14', SID, CWD), {
    kind: 'local',
    source: { session: SID, path: `${CWD}/docs/report.md` },
    anchor: '#L12-L14',
  })
  assert.deepEqual(resolveSessionReference('file:///tmp/codex-worktree/docs/report.md#L3', SID, CWD), {
    kind: 'local',
    source: { session: SID, path: `${CWD}/docs/report.md` },
    anchor: '#L3',
  })
})

test('test_codex_artifact_links_keep_external_and_fragment_links', () => {
  assert.deepEqual(resolveSessionReference('https://example.test/report:443', SID, CWD), {
    kind: 'external',
    href: 'https://example.test/report:443',
  })
  assert.equal(resolveSessionReference('#overview', SID, CWD), null)
})

test('test_codex_artifact_links_refuse_unknown_schemes_and_missing_cwd', () => {
  assert.deepEqual(resolveSessionReference('sandbox:/tmp/report.md', SID, CWD), { kind: 'refused' })
  assert.deepEqual(resolveSessionReference('./report.md', SID, ''), {
    kind: 'unavailable',
    anchor: '',
  })
})

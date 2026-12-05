from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import f217_split_evidence as evidence

git = evidence.git
DISCUSSION_PATH = 'lib/workbench/discussions.py'
SHARED_PATH = 'lib/tasks/runs.py'


def _write(repo: Path, path: str, text: str) -> None:
    file = repo / path
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text)


def _commit(repo: Path, subject: str, **files: str) -> str:
    for path, text in files.items():
        _write(repo, path, text)
        git(repo, 'add', '--', path)
    git(repo, 'commit', '-m', subject)
    return git(repo, 'rev-parse', 'HEAD')


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / 'repo'
    root.mkdir()
    git(root, 'init', '-b', 'master')
    git(root, 'config', 'user.name', 'regin test')
    git(root, 'config', 'user.email', 'regin-test@example.test')
    git(root, 'config', 'core.hooksPath', str(tmp_path / 'empty-hooks'))
    _commit(root, 'initial core', **{
        'core.txt': 'core', 'delete.txt': 'keep', 'staged.txt': 'before',
    })
    return root


def _make_mixed_branch(repo: Path) -> str:
    git(repo, 'switch', '-c', 'f214/experiment')
    oid = _commit(repo, 'F214 Discussion entry', **{
        DISCUSSION_PATH: 'discussion changes', SHARED_PATH: 'unrelated pipeline changes',
    })
    git(repo, 'switch', 'master')
    return oid


def test_f217_inventory_covers_refs_and_unique_commits(repo, tmp_path):
    base = git(repo, 'rev-parse', 'HEAD')
    git(repo, 'branch', 'merged')
    mixed = _make_mixed_branch(repo)
    remote_repo = tmp_path / 'remote.git'
    git(repo, 'clone', '--bare', str(repo), str(remote_repo))
    git(remote_repo, 'branch', 'remote-only', mixed)
    git(repo, 'remote', 'add', 'origin', str(remote_repo))
    git(repo, 'fetch', 'origin', 'master')
    git(repo, 'remote', 'add', 'offline', str(tmp_path / 'absent.git'))
    snapshot = evidence.read_refs(repo)
    remote = evidence.remote_snapshot(repo, 'origin')
    offline = evidence.remote_snapshot(repo, 'offline')

    ref_rows, commits = evidence.inventory(repo, base, snapshot, [remote, offline])

    rows = {row['ref']: row for row in ref_rows}
    assert set(rows) == {ref.ref for ref in snapshot + remote['refs']}
    assert rows['refs/heads/merged']['includedBy'] == base
    remote_only = rows['origin:refs/heads/remote-only']
    assert (remote_only['oid'], remote_only['commits']) == (mixed, [mixed])
    assert rows['refs/heads/master']['worktree'] == str(repo.resolve())
    assert rows['refs/heads/f214/experiment']['disposition'] == 'discussion'
    assert evidence.read_refs(repo) == snapshot
    _assert_commit_evidence(commits, mixed)
    _assert_remote_gap(offline)


def _assert_commit_evidence(commits, oid):
    commit, = commits
    assert commit['oid'] == oid
    assert commit['exclusivePaths'] == [DISCUSSION_PATH]
    assert commit['sharedPaths'] == [SHARED_PATH]
    assert commit['rationale']


def _assert_remote_gap(remote):
    assert remote['refs'] == []
    assert remote['error']


def test_f217_preserves_sources_and_ref_conflicts(repo, tmp_path):
    base = _commit(repo, 'Discussion start', **{DISCUSSION_PATH: 'initial discussion'})
    source = _make_mixed_branch(repo)
    evidence.preserve_sources(repo, base)
    discussion = tmp_path / 'discussion'
    git(repo, 'worktree', 'add', str(discussion), evidence.DISCUSSION.removeprefix('refs/heads/'))
    git(discussion, 'cherry-pick', '--no-commit', source)
    git(discussion, 'restore', '--source=HEAD', '--staged', '--worktree', '--', SHARED_PATH)
    git(discussion, 'commit', '-m', f'Discussion delta from {source}')
    evidence.preserve_sources(repo, base)

    assert git(repo, 'rev-parse', evidence.ARCHIVE) == base
    assert git(repo, 'rev-parse', 'f214/experiment') == source
    assert git(repo, 'show', f'{evidence.DISCUSSION}:{DISCUSSION_PATH}') == 'discussion changes'
    assert git(repo, 'diff', '--name-only', base, evidence.DISCUSSION) == DISCUSSION_PATH

    git(repo, 'update-ref', evidence.ARCHIVE, source, base)
    with pytest.raises(RuntimeError, match='与基线冲突'):
        evidence.preserve_sources(repo, base)
    assert git(repo, 'rev-parse', evidence.ARCHIVE) == source
    head = git(repo, 'rev-parse', evidence.DISCUSSION)

    git(repo, 'update-ref', '-d', evidence.ARCHIVE, source)
    git(repo, 'switch', '--orphan', 'unrelated')
    other = _commit(repo, 'unrelated root', **{'other.txt': 'unrelated'})
    git(repo, 'worktree', 'remove', str(discussion))
    git(repo, 'update-ref', evidence.DISCUSSION, other, head)
    with pytest.raises(RuntimeError, match='与基线冲突'):
        evidence.preserve_sources(repo, base)
    assert git(repo, 'rev-parse', evidence.DISCUSSION) == other
    assert not any(ref.ref == evidence.ARCHIVE for ref in evidence.read_refs(repo))


def _operator_state(repo: Path) -> tuple:
    return (
        git(repo, 'status', '--porcelain=v1'),
        git(repo, 'diff', '--binary'),
        git(repo, 'diff', '--cached', '--binary'),
        (repo / 'core.txt').read_bytes(),
        (repo / 'untracked.txt').read_bytes(),
        not (repo / 'delete.txt').exists(),
    )


def test_f217_leaves_operator_worktree_untouched(repo, tmp_path):
    base = git(repo, 'rev-parse', 'HEAD')
    _write(repo, 'core.txt', 'operator change')
    (repo / 'delete.txt').unlink()
    _write(repo, 'untracked.txt', 'operator notes')
    _write(repo, 'staged.txt', 'operator stage')
    git(repo, 'add', 'staged.txt')
    before = _operator_state(repo)

    evidence.preserve_sources(repo, base)
    isolated = tmp_path / 'core'
    git(repo, 'worktree', 'add', '-b', 'split/core', str(isolated), base)
    merged = _commit(isolated, 'separate core result', **{'isolated.txt': 'split result'})
    git(repo, 'merge', '--ff-only', 'split/core')

    assert git(repo, 'rev-parse', 'master') == merged
    assert _operator_state(repo) == before
    assert (repo / 'isolated.txt').read_text() == 'split result'


def test_f217_integration_records_verified_branch_oids(repo, tmp_path):
    base = _commit(repo, 'Discussion start', **{DISCUSSION_PATH: 'initial discussion'})
    remote = tmp_path / 'remote.git'
    git(repo, 'clone', '--bare', str(repo), str(remote))
    git(repo, 'remote', 'add', 'origin', str(remote))
    heads_before = evidence.remote_snapshot(repo, 'origin')
    source = _make_mixed_branch(repo)
    evidence.preserve_sources(repo, base)
    discussion = tmp_path / 'discussion'
    git(repo, 'worktree', 'add', str(discussion), 'feature/discussion')
    discussion_oid = _commit(discussion, 'separate discussion', **{
        DISCUSSION_PATH: 'discussion changes',
    })
    core = tmp_path / 'core'
    git(repo, 'worktree', 'add', '-b', 'split/core', str(core), base)
    git(core, 'rm', DISCUSSION_PATH)
    core_oid = _commit(core, 'isolate core')
    git(repo, 'merge', '--ff-only', 'split/core')
    checks = [{'name': '双分支差异', 'command': 'git diff --name-status', 'result': '通过'}]
    mappings = [{'sourceOid': source, 'resultOid': discussion_oid, 'paths': [DISCUSSION_PATH]}]
    record = evidence.verification_record(repo, base, checks, mappings)

    git(repo, 'notes', '--ref', evidence.NOTES, 'add', '-F', '-', core_oid,
        input=json.dumps(record, ensure_ascii=False))
    stored = json.loads(git(repo, 'notes', '--ref', evidence.NOTES, 'show', core_oid))
    assert stored == record
    assert stored['coreResultOid'] == core_oid
    assert stored['discussionOid'] == discussion_oid
    assert stored['preservedOid'] == base
    assert stored['sourceMappings'] == mappings
    assert stored['checks'] == checks
    assert git(repo, 'rev-parse', 'f214/experiment') == source
    assert evidence.remote_snapshot(repo, 'origin') == heads_before

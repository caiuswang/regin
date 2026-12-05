"""生成 F217 的 Git 来源清单并验证集成记录。"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path

ARCHIVE = 'refs/heads/archive/f217-before-split'
DISCUSSION = 'refs/heads/feature/discussion'
MASTER = 'refs/heads/master'
NOTES = 'f217-split'
REF_FORMAT = '%(refname)%09%(objectname)%09%(upstream)%09%(worktreepath)'
DISCUSSION_PATH = re.compile(r'(discussion|notebook/src/handoff\.js|f215)', re.I)
DISCUSSION_TOPIC = re.compile(r'\bdiscussions?\b|讨论|\bf21[45]\b', re.I)
FEATURE_ID = re.compile(r'(?:\bf|\bfeature\s+#?)(\d{2,})\b', re.I)
TOPIC_REF = re.compile(r'(?:^|/)(?:chore|copilot|docs|feat|fix|prototype|refactor|research)/([^/]+)$')
SUBJECT_SCOPE = re.compile(r'^\w+\(([^)]+)\)!?:')
AREAS = {
    'agent_acp': 'Agent 运行', 'agent_sdk': 'Agent 运行', 'agent_bridge': 'Agent 运行',
    'features': 'Feature 流程', 'tasks': 'Task 流程', 'defects': '缺陷流程',
    'memory': '跨会话记忆', 'topics': '主题', 'trace': '会话追踪',
    'auth': '身份与权限', 'website': '发布网站', 'hook_manager': 'Hook 管理',
    'alembic': '数据库迁移', 'docs': '文档', 'workbench': '工作台',
}


@dataclass(frozen=True)
class RefSnapshot:
    ref: str
    oid: str
    kind: str
    trackingRef: str | None = None
    worktree: str | None = None


def _git_result(repo: Path, *args: str, input: str | None = None):
    return subprocess.run(
        ['git', *args], cwd=repo, input=input, capture_output=True,
        text=True, encoding='utf-8', errors='replace', check=False,
    )


def git(repo: Path, *args: str, input: str | None = None) -> str:
    result = _git_result(repo, *args, input=input)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or f'git {args[0]} 失败')
    return result.stdout.rstrip('\n')


def _snapshot_row(line: str) -> RefSnapshot:
    ref, oid, tracking, worktree = line.split('\t')
    kind = 'local' if ref.startswith('refs/heads/') else 'remote'
    return RefSnapshot(ref, oid, kind, tracking or None, worktree or None)


def read_refs(repo: Path) -> list[RefSnapshot]:
    lines = git(repo, 'for-each-ref', f'--format={REF_FORMAT}', 'refs/heads', 'refs/remotes')
    return [_snapshot_row(line) for line in lines.splitlines()]


def _remote_refs(remote: str, heads: str) -> list[RefSnapshot]:
    result = []
    for line in heads.splitlines():
        oid, head = line.split('\t')
        tracking = f'refs/remotes/{remote}/{head.removeprefix("refs/heads/")}'
        result.append(RefSnapshot(f'{remote}:{head}', oid, 'remote', tracking))
    return result


def remote_snapshot(repo: Path, remote: str, heads: str | None = None) -> dict:
    url = git(repo, 'remote', 'get-url', remote)
    error = None
    if heads is None:
        response = _git_result(repo, 'ls-remote', '--heads', remote)
        heads = response.stdout if response.returncode == 0 else ''
        if response.returncode:
            error = response.stderr.strip() or f'git ls-remote 返回 {response.returncode}'
    refs = _remote_refs(remote, heads)
    return {'name': remote, 'url': url, 'error': error, 'refs': refs}


def _feature(name: str) -> str | None:
    match = FEATURE_ID.search(name)
    return f'F{match[1]}' if match else None


def _areas(paths: list[str]) -> list[str]:
    return sorted({
        AREAS[segment] for path in paths
        for segment in path.removesuffix('.py').split('/') if segment in AREAS
    })


def _feature_topic(subject: str, owner: str | None, areas: list[str]) -> tuple[str, str]:
    feature = _feature(subject) or owner
    scope = SUBJECT_SCOPE.search(subject)
    if feature:
        return feature, '提交主题或可达分支包含唯一功能编号，保留原引用。'
    if scope:
        return scope[1], '以提交主题中的子系统标记归档，保留原引用。'
    if len(areas) == 1:
        return areas[0], '差异中的已知路径共同指向一个子系统，保留原引用。'
    return '待确认', '主题和文件未唯一指向功能，保留原引用，拆分前需核实归属。'


def _partition(subject: str, paths: list[str], owner: str | None = None) -> dict:
    exclusive = {path for path in paths if DISCUSSION_PATH.search(path)}
    if exclusive:
        return {
            'feature': 'Discussion',
            'disposition': 'discussion',
            'exclusivePaths': sorted(exclusive),
            'sharedPaths': [path for path in paths if path not in exclusive],
            'rationale': '首父差异包含讨论代码、测试或资料，其他路径需逐项判断是否共享。',
        }
    if DISCUSSION_TOPIC.search(subject):
        return {
            'feature': 'Discussion', 'disposition': 'discussion', 'exclusivePaths': [],
            'sharedPaths': paths, 'rationale': '提交主题指向 Discussion，文件为共享路径或仅合并历史。',
        }
    areas = _areas(paths)
    feature, rationale = _feature_topic(subject, owner, areas)
    return {
        'feature': feature, 'disposition': 'deferred', 'exclusivePaths': [],
        'sharedPaths': paths, 'areas': areas, 'rationale': rationale,
    }


def _rev_list(repo: Path, base: str, oid: str) -> list[str] | None:
    exists = _git_result(repo, 'cat-file', '-e', f'{oid}^{{commit}}').returncode == 0
    if not exists:
        return None
    return git(repo, 'rev-list', '--topo-order', oid, f'^{base}').splitlines()


def _ref_record(repo: Path, base: str, ref: RefSnapshot, ahead: list[str] | None) -> dict:
    if ahead is None:
        return {**asdict(ref), 'feature': '待确认', 'disposition': 'deferred',
                'includedBy': None, 'commits': None, 'rationale': '缺少远程提交对象，无法检查祖先或文件。'}
    subject = git(repo, 'show', '-s', '--format=%s', ref.oid)
    partition = _partition(f'{ref.ref} {subject}', [])
    topic = TOPIC_REF.search(ref.ref)
    if topic and partition['feature'] == '待确认':
        partition = {'feature': topic[1], 'disposition': 'deferred',
                     'rationale': '功能分支名标明主题，保留原引用和独有提交。'}
    if not ahead:
        partition = {
            'feature': '主体', 'disposition': 'core',
            'rationale': '引用顶点已被主体基线包含，可按 OID 追溯原功能。',
        }
    return {
        **asdict(ref), 'feature': partition['feature'], 'disposition': partition['disposition'],
        'includedBy': base if not ahead else None, 'commits': ahead,
        'subject': subject, 'rationale': partition['rationale'],
    }


def _commit_record(repo: Path, oid: str, refs: list[str]) -> dict:
    parents, _, subject = git(repo, 'show', '-s', '--format=%P%n%s', oid).partition('\n')
    paths = git(repo, 'diff-tree', '--root', '-r', '--no-commit-id', '--name-only', '-z',
                '--no-renames', '--diff-merges=first-parent', oid).split('\0')
    owners = {owner for ref in refs if (owner := _feature(ref))}
    partition = _partition(subject, [path for path in paths if path],
                           next(iter(owners)) if len(owners) == 1 else None)
    return {'oid': oid, 'parents': parents.split(), 'subject': subject, 'refs': refs, **partition}


def inventory(repo: Path, base: str, refs: list[RefSnapshot], remotes: list[dict]) -> tuple:
    ref_rows, owners = [], {}
    ranges = {}
    for ref in sorted([*refs, *(ref for remote in remotes for ref in remote['refs'])],
                      key=lambda item: item.ref):
        if ref.oid not in ranges:
            ranges[ref.oid] = _rev_list(repo, base, ref.oid)
        ahead = ranges[ref.oid]
        ref_rows.append(_ref_record(repo, base, ref, ahead))
        for oid in ahead or ():
            owners.setdefault(oid, []).append(ref.ref)
    commits = [_commit_record(repo, oid, refs) for oid, refs in sorted(owners.items())]
    return ref_rows, commits


def _current_ref(repo: Path, ref: str) -> str:
    return _git_result(repo, 'rev-parse', '--verify', '--quiet', ref).stdout.strip()


def _preservation_updates(repo: Path, base: str) -> list[str]:
    existing_archive = _current_ref(repo, ARCHIVE)
    existing_discussion = _current_ref(repo, DISCUSSION)
    if existing_archive and existing_archive != base:
        raise RuntimeError(f'{ARCHIVE} 与基线冲突')
    if existing_discussion and _git_result(
        repo, 'merge-base', '--is-ancestor', base, existing_discussion,
    ).returncode:
        raise RuntimeError(f'{DISCUSSION} 与基线冲突')
    return [
        f'verify {ref} {oid}' if oid else f'create {ref} {base}'
        for ref, oid in ((ARCHIVE, existing_archive), (DISCUSSION, existing_discussion))
    ]


def preserve_sources(repo: Path, base: str) -> None:
    updates = _preservation_updates(repo, base)
    git(repo, 'update-ref', '--stdin', input='\n'.join([
        'start', f'verify {MASTER} {base}', *updates, 'prepare', 'commit', '',
    ]))


def verification_record(repo: Path, base: str, checks: list[dict], sources: list[dict]) -> dict:
    core = git(repo, 'rev-parse', MASTER)
    discussion = git(repo, 'rev-parse', DISCUSSION)
    preserved = git(repo, 'rev-parse', ARCHIVE)
    if preserved != base:
        raise RuntimeError(f'{ARCHIVE} 与基线冲突')
    for oid in (core, discussion):
        git(repo, 'merge-base', '--is-ancestor', base, oid)
    return {
        'baseOid': base, 'preservedRef': ARCHIVE, 'preservedOid': preserved,
        'discussionRef': DISCUSSION, 'discussionOid': discussion,
        'coreRef': MASTER, 'coreResultOid': core, 'sourceMappings': sources, 'checks': checks,
    }


def write_jsonl(path: Path, rows: list[dict]) -> None:
    with path.open('w', encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def _run_inventory(args) -> None:
    repo = args.repo.resolve()
    base = git(repo, 'rev-parse', f'{args.base}^{{commit}}')
    refs = ([_snapshot_row(line) for line in args.refs.read_text().splitlines()]
            if args.refs else read_refs(repo))
    worktrees = (args.worktrees.read_text() if args.worktrees else
                 git(repo, 'worktree', 'list', '--porcelain') + '\n')
    heads = args.origin_heads.read_text() if args.origin_heads else None
    remotes = [remote_snapshot(repo, name, heads if name == 'origin' else None)
               for name in git(repo, 'remote').splitlines()]
    ref_rows, commits = inventory(repo, base, refs, remotes)
    args.output.mkdir(parents=True, exist_ok=True)
    write_jsonl(args.output / 'refs.jsonl', ref_rows)
    write_jsonl(args.output / 'commits.jsonl', commits)
    (args.output / 'worktrees.txt').write_text(worktrees.rstrip() + '\n')
    sources = {
        'baseOid': base, 'preservedRef': ARCHIVE, 'discussionRef': DISCUSSION,
        'remotes': [{**remote, 'refs': [asdict(ref) for ref in remote['refs']]} for remote in remotes],
    }
    (args.output / 'sources.json').write_text(json.dumps(sources, ensure_ascii=False, indent=2) + '\n')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--repo', type=Path, default=Path.cwd())
    parser.add_argument('--base', required=True)
    parser.add_argument('--refs', type=Path)
    parser.add_argument('--worktrees', type=Path)
    parser.add_argument('--origin-heads', type=Path)
    parser.add_argument('--output', required=True, type=Path)
    _run_inventory(parser.parse_args())


if __name__ == '__main__':
    main()

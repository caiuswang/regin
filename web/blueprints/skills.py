"""Skill listing, detail, deployment (push/pull/undeploy) and regeneration."""

from __future__ import annotations

import functools
import os

from flask import Blueprint, jsonify, request
from sqlmodel import select

from lib.auth import get_current_user, require_editor
from lib.providers import (
    active_provider_skill_paths,
    build_provider,
    enabled_provider_ids,
    enabled_provider_skill_paths,
    get_active_provider,
    get_enabled_providers,
    is_provider_id,
)
from lib.rule_engines import get as get_rule_engine
from lib.orm import SessionLocal
from lib.orm.models import Repo
from lib.skills.skill_deployer import (
    deploy_python_complexity_skill,
    deploy_rules_index_skill,
    undeploy_skill,
)
from lib import audit
from lib.patterns import pattern_deployments
from lib.rules import grit_rule_index
from lib.skills import skill_coverage, skill_registry, skill_sync, skill_targets


skills_bp = Blueprint('skills', __name__)


def require_known_skill(view):
    """404 early if the URL's `<skill_id>` isn't a known skill.

    Rebuilds the skill list on each request via `skill_registry.all_ids()`
    so patterns added after the server started are picked up without a
    restart. Must be placed **below** `@require_editor` (closer to the
    function) so auth runs first and an unauthed request on an unknown
    skill still returns 401 rather than leaking 404 as a membership oracle.
    """
    @functools.wraps(view)
    def wrapper(skill_id, *args, **kwargs):
        if skill_id not in skill_registry.all_ids():
            return jsonify({'error': 'not found'}), 404
        return view(skill_id, *args, **kwargs)
    return wrapper


# ── Listing + detail ───────────────────────────────────────────

@skills_bp.route('/api/skills')
def api_skills():
    rows = [_skill_row(*state) for state in skill_sync.list_states()]
    by_type = {'auto': [], 'pattern': []}
    for r in rows:
        by_type[r['type']].append(r)
    drift_count = sum(1 for r in rows if r['state'] != skill_sync.STATE_IN_SYNC)
    payload = {
        'rows': rows,
        'by_type': by_type,
        'drift_count': drift_count,
        'total': len(rows),
        'provider': active_provider_skill_paths(),
        'enabled_providers': enabled_provider_skill_paths(),
    }
    if request.args.get('include_deployments') in ('1', 'true'):
        payload.update(_deployments_payload(pattern_deployments.list_deployments()))
        payload.update(skill_coverage.coverage_payload())
    return jsonify(payload)


def _skill_row(sid, stype, src, dep, state) -> dict:
    entry = skill_registry.get(sid)
    if stype == 'pattern':
        href = f'/patterns/{entry["procedure_id"]}'
    else:
        href = f'/skills/{sid}'
    return {
        'id': sid,
        'type': stype,
        'state': state,
        'source': src,
        'deployed': dep,
        'href': href,
    }


def _deployments_payload(all_deps: list) -> dict:
    by_skill = {}
    by_project = {}
    for d in all_deps:
        by_skill.setdefault(d['pattern_slug'], []).append(d)
        if d.get('scope') == 'project':
            by_project.setdefault(d.get('project_id'), {
                'project_id': d['project_id'],
                'project_name': d.get('project_name'),
                'project_path': d.get('project_path'),
                'items': [],
            })['items'].append(d)
    return {
        'deployments': all_deps,
        'deployments_by_skill': by_skill,
        'deployments_by_project': sorted(
            by_project.values(), key=lambda x: (x['project_name'] or '')
        ),
    }


@skills_bp.route('/api/skills/<skill_id>')
@require_known_skill
def api_skill_detail(skill_id):
    entry = skill_registry.get(skill_id)
    if entry['type'] == 'pattern':
        return jsonify({'redirect': f'/patterns/{entry["procedure_id"]}'})

    state = skill_sync.state(skill_id)
    source = skill_registry.source_path(skill_id)
    deployed = skill_registry.deployed_path(skill_id)

    body_md = None
    preview_path = None
    if entry['type'] == 'auto':
        # Auto-deployed skills (e.g. grit-rules) store the real body in content.md
        # and SKILL.md is just a shim pointing to it.
        content_md = os.path.join(deployed, 'content.md')
        preview_path = content_md if os.path.isfile(content_md) else os.path.join(deployed, 'SKILL.md')

    if preview_path and os.path.isfile(preview_path):
        with open(preview_path) as f:
            raw = f.read()
        if raw.startswith('---'):
            parts = raw.split('---', 2)
            body_md = parts[2] if len(parts) >= 3 else raw
        else:
            body_md = raw

    files = []

    return jsonify({
        'skill_id': skill_id,
        'entry': entry,
        'state': state,
        'source_rel': source,
        'deployed': deployed,
        'body_md': body_md,
        'files': files,
        'provider': active_provider_skill_paths(),
        'enabled_providers': enabled_provider_skill_paths(),
    })


# ── Deployment: pull / push / push-to-project ──────────────────
#
# A push writes one copy per *target* (skill dir family), not per provider:
# providers that read the shared `.agents/skills` get one copy there
# (`lib.skills.skill_targets`, R1), and a recorded copy in such a provider's
# own dir is retired in the same push so it never sees the skill twice (R2).

@skills_bp.route('/api/skills/<skill_id>/pull', methods=['POST'])
@require_editor
@require_known_skill
def api_skills_pull(skill_id):
    result = skill_sync.pull(skill_id)
    ok = not result.startswith(('refused:', 'skipped:'))
    return jsonify({'ok': ok, 'msg': result})


def _result_ok(result: str) -> bool:
    return not result.startswith(('refused:', 'skipped:', 'confirm-force:'))


def _global_plan(skill_id, providers) -> tuple[dict, str | None]:
    """Targets a global push writes, the active provider's first: its copy
    carries the drift check and is the only one an auto skill deploys to."""
    plan = skill_targets.write_targets(providers)
    active = skill_targets.reach(get_active_provider()).write_target
    if skill_registry.get(skill_id)['type'] == 'auto':
        plan = {t: pids for t, pids in plan.items() if t == active}
    ordered = dict(sorted(plan.items(), key=lambda kv: kv[0] != active))
    return ordered, active


def _push_global_target(skill_id, target, active, force) -> tuple[str, str]:
    if target == active:
        return skill_sync.push(skill_id, force=force), skill_registry.deployed_path(skill_id)
    path = os.path.join(str(skill_targets.global_dir(target)), skill_id)
    return skill_sync.push_to_target_global(skill_id, target), path


@skills_bp.route('/api/skills/<skill_id>/push', methods=['POST'])
@require_editor
@require_known_skill
def api_skills_push(skill_id):
    data = request.get_json(silent=True) or {}
    force = data.get('force', False)
    providers = _enabled_skill_providers()
    plan, active = _global_plan(skill_id, providers)
    if not plan:
        return jsonify({'ok': False, 'msg': 'refused: no enabled provider supports skills'})
    user = get_current_user()
    before = _recorded_targets(skill_id, 'global', None)
    results = []
    for target, pids in plan.items():
        result, path = _push_global_target(skill_id, target, active, force)
        if result.startswith('confirm-force:'):
            return jsonify({'ok': False, 'confirm_force': True,
                            'msg': result[len('confirm-force: '):]})
        ok = _result_ok(result)
        results.append({'target': target, 'providers': pids, 'ok': ok, 'msg': result})
        if ok:
            _record_deployment(skill_id, 'global', None, target, path, user)
    retired = _retired_since(skill_id, 'global', None, providers, results, before)
    return jsonify({
        'ok': all(r['ok'] for r in results),
        'msg': '; '.join(f"{r['target']}: {r['msg']}" for r in results),
        'per_target': results,
        'retired': retired,
    })


def _record_deployment(skill_id, scope, repo, target, deployed_path, user,
                       action='deploy_pattern'):
    """Write the pattern_deployments row + audit entry for one deploy."""
    uid = user['id'] if user else None
    pattern_deployments.record_deployment(
        skill_id, scope, repo.id if repo else None, deployed_path, uid, target=target,
    )
    detail = {'scope': scope, 'path': deployed_path, 'target': target}
    if repo is not None:
        detail.update({'project_id': repo.id, 'project_name': repo.name})
    audit.log_action(uid, user['username'] if user else 'anon',
                     action, f'pattern:{skill_id}', detail)


def _target_base(target, repo) -> str:
    if repo is None:
        return str(skill_targets.global_dir(target))
    return os.path.join(repo.path, *skill_targets.project_subpath(target))


def _recorded_targets(skill_id, scope, project_id) -> set[str]:
    return {d['target'] for d in pattern_deployments.list_deployments(pattern_slug=skill_id)
            if d['scope'] == scope and d['project_id'] == project_id}


def _retired_since(skill_id, scope, project_id, providers, results, before) -> list[dict]:
    """The recorded own-dir copies this push retired (R2 runs in the deployer
    on every shared-dir write; this only reports what it removed)."""
    written = [r['target'] for r in results if r['ok']]
    after = _recorded_targets(skill_id, scope, project_id)
    return [{'target': t, 'providers': pids}
            for t, pids in skill_targets.redundant_targets(providers, written).items()
            if t in before and t not in after]


def _push_skill_to_target(skill_id, target, pids, repo, force):
    """Push one skill to one target's project dir; return a result row."""
    target_dir = _target_base(target, repo)
    row = {'target': target, 'providers': pids, 'target_dir': target_dir}
    try:
        result = skill_sync.push(skill_id, force=force, target_dir=target_dir)
    except FileNotFoundError as exc:
        return {**row, 'ok': False, 'msg': f'cannot deploy: {exc}'}
    if result.startswith('confirm-force:'):
        return {**row, 'ok': False, 'confirm_force': True,
                'msg': result[len('confirm-force: '):]}
    return {**row, 'ok': _result_ok(result), 'msg': result}


def _drift_response(results):
    """JSON response if any target reports drift needing force, else None."""
    needs_force = [r for r in results if r.get('confirm_force')]
    if not needs_force:
        return None
    drifted = ', '.join(r['target'] for r in needs_force)
    return jsonify({
        'ok': False,
        'confirm_force': True,
        'msg': f"Drift detected on {drifted}. Force overwrite?",
        'per_target': results,
    })


def _finalize_project_push(skill_id, repo, results, providers, before):
    """Turn per-target push results into a JSON response, recording a
    deployment row for each target that succeeded."""
    drift = _drift_response(results)
    if drift is not None:
        return drift

    succeeded = [r for r in results if r['ok']]
    failed = [r for r in results if not r['ok']]

    user = get_current_user() if succeeded else None
    for r in succeeded:
        _record_deployment(skill_id, 'project', repo, r['target'],
                           os.path.join(r['target_dir'], skill_id), user)
    retired = _retired_since(skill_id, 'project', repo.id, providers, results, before)

    if failed:
        problems = '; '.join(f"{r['target']}: {r['msg']}" for r in failed)
        return jsonify({'ok': False, 'msg': problems, 'per_target': results,
                        'retired': retired})

    return jsonify({
        'ok': True,
        'msg': f'Pushed {skill_id} to {len(succeeded)} target(s) in {repo.name}',
        'per_target': results,
        'retired': retired,
    })


@skills_bp.route('/api/skills/<skill_id>/push-to-project', methods=['POST'])
@require_editor
@require_known_skill
def api_skills_push_to_project(skill_id):
    entry = skill_registry.get(skill_id)
    if entry['type'] == 'auto':
        return jsonify({'ok': False, 'msg': f'{skill_id} is an auto skill and cannot be pushed to a project'})

    data = request.get_json(silent=True) or {}
    project_id = data.get('project_id')
    force = data.get('force', False)
    if not project_id:
        return jsonify({'ok': False, 'msg': 'project_id is required'}), 400

    with SessionLocal() as session:
        repo = session.exec(
            select(Repo).where(Repo.id == project_id, Repo.is_active == 1)
        ).first()
    if repo is None:
        return jsonify({'ok': False, 'msg': f'project {project_id} not found or inactive'}), 404

    providers = _enabled_skill_providers()
    before = _recorded_targets(skill_id, 'project', repo.id)
    results = [_push_skill_to_target(skill_id, t, pids, repo, force)
               for t, pids in skill_targets.write_targets(providers).items()]
    return _finalize_project_push(skill_id, repo, results, providers, before)


# ── Deployment listing + removal ───────────────────────────────

@skills_bp.route('/api/skills/<skill_id>/deployments', methods=['GET'])
@require_known_skill
def api_skills_deployments(skill_id):
    rows = pattern_deployments.list_deployments(pattern_slug=skill_id)
    for r in rows:
        r['tracked'] = True
    rows.extend(pattern_deployments.untracked_project_deployments(skill_id))
    return jsonify({'deployments': rows})


@skills_bp.route('/api/skills/<skill_id>/backfill-deployment', methods=['POST'])
@require_editor
@require_known_skill
def api_skills_backfill_deployment(skill_id):
    """Record a project deployment that already exists on disk.

    Unlike push-to-project this copies nothing — it only writes the missing
    `pattern_deployments` row for a skill dir that is physically present in
    the repo. Guards against recording a phantom deployment by verifying the
    directory exists first.
    """
    data = request.get_json(silent=True) or {}
    project_id = data.get('project_id')
    if project_id is None:
        return jsonify({'ok': False, 'msg': 'project_id required'}), 400

    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
    if repo is None:
        return jsonify({'ok': False, 'msg': f'project {project_id} not found'}), 404

    providers, err = _providers_for_request(data.get('provider'))
    if err:
        return err

    user = get_current_user()
    recorded = []
    for target in _read_targets(providers):
        deployed_path_val = os.path.join(_target_base(target, repo), skill_id)
        if not os.path.isdir(deployed_path_val):
            continue
        _record_deployment(skill_id, 'project', repo, target, deployed_path_val,
                           user, action='backfill_deployment')
        recorded.append(target)

    if not recorded:
        return jsonify({
            'ok': False,
            'msg': f'{skill_id} is not deployed under any enabled provider in {repo.name}',
        }), 400

    return jsonify({
        'ok': True,
        'msg': f'Recorded {skill_id} → {repo.name} ({", ".join(recorded)})',
    })


def _read_targets(providers) -> list[str]:
    out: list[str] = []
    for p in providers:
        for t in skill_targets.reach(p).reads:
            if t not in out:
                out.append(t)
    return out


def _undeploy_targets(skill_id, scope, project_id, args):
    """R3: resolve which targets an undeploy removes.

    `target=T` removes T. `provider=P` removes P's copy unless it sits in a
    target another enabled provider also reads — that is a 409 naming the
    co-readers, so the caller can undeploy the target instead. Neither removes
    every enabled provider's write target plus any target holding a row.
    Returns `(targets, error_response)`.
    """
    recorded = _recorded_targets(skill_id, scope, project_id)
    target = args.get('target')
    if target:
        if not skill_targets.is_target_id(target):
            return None, (jsonify({'ok': False, 'msg': f'unknown target: {target}'}), 400)
        return [target], None
    providers = _enabled_skill_providers()
    pid = args.get('provider')
    if not pid:
        planned = list(skill_targets.write_targets(providers))
        return planned + sorted(recorded - set(planned)), None
    if not is_provider_id(pid):
        return None, (jsonify({'ok': False, 'msg': f'unknown provider: {pid}'}), 400)
    reach = skill_targets.reach_by_id(pid)
    targets = [t for t in reach.reads if t in recorded] or [
        t for t in (reach.write_target,) if t]
    return _refuse_shared(skill_id, pid, targets, providers)


def _refuse_shared(skill_id, pid, targets, providers):
    for target in targets:
        co_readers = [q for q in skill_targets.readers(target, providers) if q != pid]
        if co_readers:
            return None, (jsonify({
                'ok': False,
                'msg': (f'{skill_id} for {pid} is in the shared {target} skills dir, '
                        f'also read by {", ".join(co_readers)}; undeploy target '
                        f'{target} instead'),
                'target': target,
                'co_readers': co_readers,
            }), 409)
    return targets, None


def _losing_providers(targets) -> list[str]:
    out: set[str] = set()
    for t in targets:
        out.update(skill_targets.all_skill_readers(t))
    return sorted(out)


@skills_bp.route('/api/skills/<skill_id>/project-deployment/<int:project_id>', methods=['DELETE'])
@require_editor
@require_known_skill
def api_skills_remove_project_deployment(skill_id, project_id):
    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
    if repo is None:
        return jsonify({'ok': False, 'msg': f'project {project_id} not found'}), 404

    targets, err = _undeploy_targets(skill_id, 'project', repo.id, request.args)
    if err:
        return err

    removed_targets = _undeploy_from_project(skill_id, repo, targets)

    # Also strip the pattern's grit rules from the repo's `.grit/` (mirror of
    # the sync done on project push). Best-effort — never block the undeploy.
    try:
        from lib.rules import grit_rule_index
        grit_rule_index.remove_guide_rules_from_repo(skill_id, repo.path)
    except Exception:
        pass

    _audit_project_undeploy(get_current_user(), skill_id, repo, {
        'targets': targets, 'removed': removed_targets})
    return jsonify({
        'ok': True,
        'msg': f'removed {skill_id} from {repo.name}'
               f' ({", ".join(removed_targets) or "nothing deployed"})',
        'targets': removed_targets,
        'providers_losing': _losing_providers(removed_targets),
    })


def _undeploy_from_project(skill_id, repo, targets) -> list[str]:
    removed = []
    for target in targets:
        fs_removed = undeploy_skill(skill_id, target_dir=_target_base(target, repo))
        row_removed = pattern_deployments.remove_deployment(
            skill_id, 'project', repo.id, target=target,
        )
        if fs_removed or row_removed:
            removed.append(target)
    return removed


def _audit_project_undeploy(user, skill_id, repo, outcome: dict) -> None:
    audit.log_action(
        user['id'] if user else None,
        user['username'] if user else 'anon',
        'undeploy_pattern',
        f'pattern:{skill_id}',
        {'scope': 'project', 'project_id': repo.id,
         'project_name': repo.name, **outcome},
    )


# GET /api/repos lives in web/blueprints/repos.py. The skills push-to-project
# flow now reads from there (it returns an envelope with the same id/name/path
# fields, just nested under `repos`).


@skills_bp.route('/api/pattern-deployments', methods=['GET'])
def api_pattern_deployments_list():
    return jsonify({'deployments': pattern_deployments.list_deployments()})


def _enabled_skill_providers():
    """Enabled providers that actually support skills deployment."""
    return [p for p in get_enabled_providers() if p.capabilities.skills]


def _providers_for_request(requested_provider):
    """Resolve the provider(s) a skill op targets from request input.

    A blank value fans out over every enabled provider. A non-blank value is
    validated against the registry first so a malformed `?provider=` returns a
    400 instead of letting `build_provider` raise an uncaught ValueError (a
    500). Returns `(providers, error)` where `error` is a ready
    `(json, status)` response tuple, or None when the resolution succeeded.
    """
    if not requested_provider:
        return _enabled_skill_providers(), None
    if not is_provider_id(requested_provider):
        return None, (
            jsonify({'ok': False, 'msg': f'unknown provider: {requested_provider}'}),
            400,
        )
    return [build_provider(requested_provider)], None


@skills_bp.route('/api/skills/<skill_id>/undeploy', methods=['POST'])
@require_editor
@require_known_skill
def api_skills_undeploy(skill_id):
    """Remove the global copies; linked rules are disabled once, not per target."""
    args = {**request.args, **(request.get_json(silent=True) or {})}
    targets, err = _undeploy_targets(skill_id, 'global', None, args)
    if err:
        return err
    msgs, removed = [], []
    for idx, target in enumerate(targets):
        try:
            result = skill_sync.undeploy(
                skill_id, target_dir=str(skill_targets.global_dir(target)),
                disable_linked_rules=(idx == 0),
            )
            # undeploy removes the files, not the record; without this the
            # ledger keeps reporting the skill as globally deployed.
            row_removed = pattern_deployments.remove_deployment(
                skill_id, 'global', None, target=target,
            )
            if result.startswith('removed') or row_removed:
                removed.append(target)
            msgs.append(f'{target}: {result}')
        except Exception as exc:
            msgs.append(f'{target}: {exc}')
    return jsonify({'ok': True, 'msg': '; '.join(msgs), 'targets': removed,
                    'providers_losing': _losing_providers(removed)})


# ── Auto-skill regeneration (grit-rules and friends) ───────

@skills_bp.route('/api/skills/<skill_id>/regenerate', methods=['POST'])
@require_known_skill
def api_skills_regenerate(skill_id):
    entry = skill_registry.get(skill_id)
    if entry['type'] != 'auto':
        return jsonify({'ok': False, 'msg': 'only auto skills can be regenerated'})
    if skill_id == 'grit-rules':
        summary = grit_rule_index.regenerate(write_guides=True)
        deploy_rules_index_skill(summary['rules_md'])
        return jsonify({'ok': True, 'msg': f"Regenerated: {summary['rules']} rules indexed and deployed"})
    if skill_id == 'python-complexity':
        path = deploy_python_complexity_skill()
        return jsonify({'ok': True, 'msg': f"Regenerated: python-complexity deployed to {path}"})
    return jsonify({'ok': False, 'msg': f'unknown auto skill: {skill_id}'})

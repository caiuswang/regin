"""A project's step stages on the web — list, add, edit, remove, reorder.

`<project>` is a registered repo's id, or `default` for the global list that
features with no project read and that a project copies on its first write.
Reads are any authenticated role; writes are editor-or-better, the same split
as the feature ledger.
"""

from __future__ import annotations

from typing import Optional

from flask import Blueprint, jsonify, request

from lib.auth import require_auth, require_editor
from lib.features import stages
from lib.tasks import output_language, prompt_locale

project_stages_bp = Blueprint("project_stages", __name__)


class _BadProject(Exception):
    pass


def _project(raw: str) -> Optional[int]:
    if raw == "default":
        return None
    try:
        return int(raw)
    except ValueError as exc:
        raise _BadProject(raw) from exc


def _payload() -> dict:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _refused(exc: stages.StageError):
    return jsonify({"error": str(exc), "field": exc.field}), exc.status


def _call(raw: str, fn, *args):
    try:
        return fn(_project(raw), *args), None
    except _BadProject:
        return None, (jsonify({"error": f"unknown project: {raw}"}), 404)
    except stages.StageError as exc:
        return None, _refused(exc)


@project_stages_bp.route("/api/projects/<project>/stages")
@require_auth
def api_list_stages(project: str):
    def read(project_id):
        stages.require_project(project_id)
        return stages.list_stages(project_id)
    body, error = _call(project, read)
    return error or jsonify(body)


@project_stages_bp.route("/api/projects/<project>/stages", methods=["POST"])
@require_editor
def api_add_stage(project: str):
    body, error = _call(project, stages.add_stage, _payload())
    return error or (jsonify({"stage": body}), 201)


@project_stages_bp.route("/api/projects/<project>/stages/order",
                         methods=["PUT"])
@require_editor
def api_reorder_stages(project: str):
    body, error = _call(project, stages.reorder, _payload().get("keys"))
    return error or jsonify(body)


@project_stages_bp.route("/api/projects/<project>/stages/<key>",
                         methods=["PATCH"])
@require_editor
def api_update_stage(project: str, key: str):
    body, error = _call(project, stages.update_stage, key, _payload())
    return error or jsonify({"stage": body})


@project_stages_bp.route("/api/projects/<project>/stages/<key>",
                         methods=["DELETE"])
@require_editor
def api_remove_stage(project: str, key: str):
    body, error = _call(project, stages.remove_stage, key)
    return error or jsonify(body)


def _numbered(raw: str) -> Optional[int]:
    try:
        return int(raw)
    except ValueError:
        return None


@project_stages_bp.route("/api/projects/<project>/output-language")
@require_auth
def api_project_output_language(project: str):
    """The project's own output language and what a run under it resolves to.
    `default` answers the global setting alone."""
    project_id = None if project == "default" else _numbered(project)
    if project != "default":
        try:
            if project_id is None:
                raise stages.StageNotFound(project)
            stages.require_project(project_id)
        except stages.StageError:
            return jsonify({"error": f"unknown project: {project}"}), 404
    language, source = output_language.resolve(project_id)
    return jsonify({"output_language": output_language.project_language(
                        project_id) or None,
                    "effective": language, "source": source})


@project_stages_bp.route("/api/projects/<int:project_id>/output-language",
                         methods=["PATCH"])
@require_editor
def api_set_project_output_language(project_id: int):
    try:
        value = output_language.set_project_language(
            project_id, _payload().get("output_language"))
    except output_language.LanguageError as exc:
        return jsonify({"error": str(exc), "field": exc.field}), exc.status
    language, source = output_language.resolve(project_id)
    return jsonify({"output_language": value, "effective": language,
                    "source": source})


@project_stages_bp.route("/api/projects/<int:project_id>/prompt-locale")
@require_auth
def api_project_prompt_locale(project_id: int):
    """The project's pinned prompt locale, what it would infer without one,
    and what a run under it resolves to."""
    try:
        stages.require_project(project_id)
    except stages.StageError:
        return jsonify({"error": f"unknown project: {project_id}"}), 404
    return jsonify(_prompt_locale_view(project_id))


@project_stages_bp.route("/api/projects/<int:project_id>/prompt-locale",
                         methods=["PATCH"])
@require_editor
def api_set_project_prompt_locale(project_id: int):
    try:
        prompt_locale.set_project_prompt_locale(
            project_id, _payload().get("prompt_locale"))
    except prompt_locale.PromptLocaleError as exc:
        return jsonify({"error": str(exc), "field": exc.field}), exc.status
    return jsonify(_prompt_locale_view(project_id))


def _prompt_locale_view(project_id: int) -> dict:
    from lib.prompts.locale import LOCALE_LABELS, LOCALES

    locale, source = prompt_locale.resolve(project_id)
    return {"prompt_locale": prompt_locale.project_prompt_locale(project_id),
            "inferred": prompt_locale.inferred(project_id),
            "effective": locale, "source": source,
            "locales": [{"id": loc, "label": LOCALE_LABELS[loc]}
                        for loc in LOCALES]}


@project_stages_bp.route("/api/projects/<int:project_id>/task-prompts")
@require_auth
def api_project_task_prompts(project_id: int):
    """The task-run surfaces a run under this project renders, in the locale
    it resolves to, each flagged when that locale's body is a user edit."""
    from lib.prompt_templates import surfaces_in_area

    try:
        stages.require_project(project_id)
    except stages.StageError:
        return jsonify({"error": f"unknown project: {project_id}"}), 404
    locale, source = prompt_locale.resolve(project_id)
    return jsonify({"locale": locale, "source": source,
                    "surfaces": surfaces_in_area("task-run", locale)})

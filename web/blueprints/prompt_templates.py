"""CRUD + lookup endpoints for user-managed prompt templates."""

from __future__ import annotations

from flask import Blueprint, jsonify, request

from lib.auth import require_editor
from lib.prompts.locale import BASE_LOCALE, normalize_locale
from lib.prompt_templates import (
    PromptTemplateError,
    create_template,
    delete_template,
    get_template_by_slug,
    get_template_for_locale,
    list_templates,
    reset_locale_to_default,
    reset_skeleton_to_default,
    save_locale_body,
    update_template,
    validate_locale_body,
)


prompt_templates_bp = Blueprint("prompt_templates", __name__)


def _err(exc: Exception, status: int = 400):
    return jsonify({"ok": False, "error": str(exc)}), status


def _locale(payload: dict | None = None) -> str | None:
    """The locale a request addresses — ``?locale=`` or a payload ``locale``;
    None means the pre-locale API (the base row, unchanged)."""
    raw = request.args.get("locale") or (payload or {}).get("locale")
    return raw.strip() if isinstance(raw, str) and raw.strip() else None


def _status(exc: Exception) -> int:
    return 404 if "not found" in str(exc) or "no built-in" in str(exc) else 400


@prompt_templates_bp.route("/api/prompt-templates")
def api_prompt_templates_list():
    # Optional ?kind=fragment|skeleton filter for the tabbed management UI.
    kind = (request.args.get("kind") or "").strip() or None
    return jsonify({"ok": True, "templates": list_templates(kind)})


@prompt_templates_bp.route("/api/agents")
def api_agents_list():
    """The configured external agents a skeleton can be *bound* to, plus the
    topic-proposal default — the option set for the per-surface agent picker."""
    from lib.prompts.agents import configured_agents, default_agent_id

    return jsonify({
        "ok": True,
        "agents": configured_agents(),
        "default": default_agent_id(),
    })


@prompt_templates_bp.route("/api/prompt-templates/<slug>")
def api_prompt_templates_get(slug: str):
    locale = _locale()
    try:
        template = (get_template_for_locale(slug, locale) if locale
                    else get_template_by_slug(slug))
    except PromptTemplateError as exc:
        return _err(exc)
    if template is None:
        return jsonify({"ok": False, "error": "not found"}), 404
    return jsonify({"ok": True, "template": template})


@prompt_templates_bp.route("/api/prompt-templates", methods=["POST"])
@require_editor
def api_prompt_templates_create():
    payload = request.get_json(silent=True) or {}
    try:
        template = create_template(payload)
    except PromptTemplateError as exc:
        return _err(exc)
    return jsonify({"ok": True, "template": template})


@prompt_templates_bp.route("/api/prompt-templates/<slug>", methods=["PATCH"])
@require_editor
def api_prompt_templates_update(slug: str):
    payload = request.get_json(silent=True) or {}
    locale = _locale(payload)
    try:
        if locale is None:
            template = update_template(slug, payload)
        else:
            rest = {k: v for k, v in payload.items() if k not in ("body", "locale")}
            if "body" in payload and normalize_locale(locale) != BASE_LOCALE:
                validate_locale_body(slug, (payload["body"] or "").strip())
            if rest:
                update_template(slug, rest)
            template = (save_locale_body(slug, locale, payload["body"])
                        if "body" in payload
                        else get_template_for_locale(slug, locale))
    except PromptTemplateError as exc:
        return _err(exc, _status(exc))
    return jsonify({"ok": True, "template": template})


@prompt_templates_bp.route("/api/prompt-templates/<slug>", methods=["DELETE"])
@require_editor
def api_prompt_templates_delete(slug: str):
    try:
        template = delete_template(slug)
    except PromptTemplateError as exc:
        status = 404 if "not found" in str(exc) else 400
        return _err(exc, status)
    return jsonify({"ok": True, "template": template})


@prompt_templates_bp.route("/api/prompt-templates/<slug>/reset", methods=["POST"])
@require_editor
def api_prompt_templates_reset(slug: str):
    """Restore a builtin skeleton's body + variables to its registered default;
    with a locale, drop only that locale's saved version."""
    locale = _locale(request.get_json(silent=True))
    try:
        template = (reset_locale_to_default(slug, locale) if locale
                    else reset_skeleton_to_default(slug))
    except PromptTemplateError as exc:
        return _err(exc, _status(exc))
    return jsonify({"ok": True, "template": template})


__all__ = ["prompt_templates_bp"]

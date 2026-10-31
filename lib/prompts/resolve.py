"""``render_surface`` — the DB-backed, fallback-safe entry point call sites use.

Resolution order for a surface id:

1. the stored ``prompt_templates`` row body (a user edit, or the seeded default);
2. rendered with ``{{var}}`` from ``context`` and ``{{include:slug}}`` expanded
   from other rows;
3. on **any** render error, the built-in ``default_body`` from the registry,
   logged as a warning — so a broken user edit degrades instead of crashing a run.

Only if the built-in default itself fails to render (a regin bug, not a user
edit) does the error propagate.

In a non-base locale (``locale=`` or the ambient ``using_locale``) the same
order runs over that locale's versions first — the stored
``prompt_template_bodies`` row, then the surface's built-in for the locale —
and only a surface with neither renders its base (``en``) version.
``{{include:slug}}`` resolves in the same locale.
"""

from __future__ import annotations

from typing import Mapping

from sqlalchemy.exc import OperationalError

from lib.activity_log import get_activity_logger
from lib.prompts.engine import PromptRenderError, render, render_segments
from lib.prompts.locale import BASE_LOCALE, current_locale, normalize_locale
from lib.prompts.registry import get_surface
from lib.prompts.segments import Traced, tracing

log = get_activity_logger("prompts")


def _stored_body(slug: str) -> str | None:
    """The stored template body for ``slug`` (None if no row / empty body).

    Imported lazily to keep ``lib.prompts`` importable before the ORM is set up.
    A missing/unreadable ``prompt_templates`` table (an abnormally initialized
    DB) degrades to the built-in default rather than crashing the run — the
    same never-break guarantee we give a broken user edit.
    """
    from lib.prompt_templates import get_template_by_slug

    try:
        row = get_template_by_slug(slug)
    except OperationalError:
        log.write("prompt_store_unavailable", surface=slug)
        return None
    if not row:
        return None
    body = row.get("body")
    return body if body else None


def _stored_locale_body(slug: str, locale: str) -> str | None:
    from lib.prompt_templates import get_locale_body

    try:
        return get_locale_body(slug, locale)
    except OperationalError:
        log.write("prompt_store_unavailable", surface=slug, locale=locale)
        return None


def _localized_body(slug: str, locale: str) -> str | None:
    """``slug``'s body in a non-base ``locale``: stored, else built-in."""
    stored = _stored_locale_body(slug, locale)
    if stored is not None:
        return stored
    surface = get_surface(slug)
    return surface.default_body_for(locale) if surface else None


def _include_loader(slug: str) -> str | None:
    """Resolve ``{{include:slug}}`` in the current locale — that locale's
    version first, then a stored base row body, else a registered surface's
    built-in default, else None (→ MissingInclude → fallback)."""
    locale = current_locale()
    if locale != BASE_LOCALE:
        body = _localized_body(slug, locale)
        if body is not None:
            return body
    body = _stored_body(slug)
    if body is not None:
        return body
    surface = get_surface(slug)
    return surface.default_body() if surface else None


def _rendered(body: str, ctx: Mapping[str, object], surface_id: str) -> str:
    """``body`` rendered; a ``Traced`` carrying its segments while
    ``tracing_segments()`` is on, else a plain ``str``."""
    if not tracing():
        return render(body, ctx, include_loader=_include_loader)
    return Traced(render_segments(body, ctx, include_loader=_include_loader,
                                  surface=surface_id))


def _render_base(surface, ctx: Mapping[str, object]) -> str:
    default_body = surface.default_body()
    stored = _stored_body(surface.id)
    body = stored if stored is not None else default_body
    try:
        return _rendered(body, ctx, surface.id)
    except PromptRenderError as exc:
        if stored is None:
            # The built-in default is broken — a regin bug, not a user edit.
            log.error("prompt_default_render_failed", surface=surface.id, error=str(exc), exc_info=True)
            raise
        log.write("prompt_fell_back_to_default", surface=surface.id, error=str(exc))
        return _rendered(default_body, ctx, surface.id)


def _render_localized(surface, ctx: Mapping[str, object], locale: str) -> str:
    builtin = surface.default_body_for(locale)
    stored = _stored_locale_body(surface.id, locale)
    if stored is not None:
        try:
            return _rendered(stored, ctx, surface.id)
        except PromptRenderError as exc:
            log.write("prompt_fell_back_to_default", surface=surface.id,
                      locale=locale, error=str(exc))
    if builtin is not None:
        return _rendered(builtin, ctx, surface.id)
    return _render_base(surface, ctx)


def render_surface(surface_id: str, context: Mapping[str, object] | None = None,
                   *, locale: str | None = None) -> str:
    """Render the prompt for ``surface_id`` against ``context``, in ``locale``
    (default: the ambient ``using_locale``, else ``en``).

    Never raises for a bad *user edit*: falls back to the built-in default and
    logs. Raises ``KeyError`` only for an unregistered surface id.
    """
    surface = get_surface(surface_id)
    if surface is None:
        raise KeyError(f"unknown prompt surface: {surface_id}")
    ctx = context or {}
    if locale is None:
        return _render_in(surface, ctx, current_locale())
    from lib.prompts.locale import using_locale

    with using_locale(normalize_locale(locale) or BASE_LOCALE) as active:
        return _render_in(surface, ctx, active)


def _render_in(surface, ctx: Mapping[str, object], locale: str) -> str:
    if locale == BASE_LOCALE:
        return _render_base(surface, ctx)
    return _render_localized(surface, ctx, locale)


def render_body(body: str, context: Mapping[str, object] | None = None) -> str:
    """Render a stored body that belongs to no registered surface, with
    ``{{include:slug}}`` resolved as ``render_surface`` resolves it. Raises
    ``PromptRenderError``: the caller owns the fallback, having no registered
    default to fall back to."""
    return render(body, context or {}, include_loader=_include_loader)


__all__ = ["render_body", "render_surface"]

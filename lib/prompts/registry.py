"""Registry of prompt *surfaces* — every external-agent prompt regin builds.

A surface pairs a stable ``id`` (also the ``prompt_templates`` slug) with the
built-in ``default_body`` — the literal that used to be an f-string at the call
site, now carrying ``{{variable}}`` placeholders — and the ``variables`` that
body interpolates. Seeding turns each surface into a ``builtin`` skeleton row;
the call site renders it via ``render_surface`` and falls back to
``default_body`` when the stored row is edited into something invalid.

``default_body`` may be a plain string or a zero-arg callable (lazy) so a
surface whose default lives as a module constant elsewhere (the grader judges,
the memory prompts) can register without an import cycle.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Callable, Mapping, Optional, Union

DefaultBody = Union[str, Callable[[], str]]


@dataclass(frozen=True)
class PromptVariable:
    """One ``{{name}}`` a surface's body interpolates — drives the UI palette."""

    name: str
    description: str = ""
    example: str = ""
    required: bool = True
    # Non-base translations of ``description``, keyed by locale.
    descriptions: Mapping[str, str] = field(default_factory=dict)

    def description_for(self, locale: str) -> str:
        return self.descriptions.get(locale) or self.description

    def all_descriptions(self) -> dict[str, str]:
        """The description in every locale it has, base included."""
        from lib.prompts.locale import BASE_LOCALE

        return {BASE_LOCALE: self.description, **self.descriptions}


@dataclass(frozen=True)
class PromptSurface:
    """An editable prompt regin pipes to an external agent."""

    id: str
    label: str
    area: str
    _default_body: DefaultBody
    description: str = ""
    kind: str = "skeleton"
    variables: tuple[PromptVariable, ...] = ()
    applies_to: tuple[str, ...] = ()
    # Custom session tags a run spawned from this surface self-applies (as
    # source='auto'). Opt-in: a surface that declares none is only marked on
    # the origin axis. This is how prompt management decides what a prompt's
    # sessions are tagged with — the tag lives with the prompt, not derived
    # blindly from the surface id. Consumed at ingest by
    # `_stamp_llm_stage_origins` (lib/trace/trace_service/ingest.py).
    tags: tuple[str, ...] = ()
    # Built-in bodies for non-base locales. The base (``en``) is
    # ``_default_body``; a locale missing here falls back to it at render.
    localized_bodies: Mapping[str, str] = field(default_factory=dict)

    def default_body(self) -> str:
        body = self._default_body
        return body() if callable(body) else body

    def default_body_for(self, locale: str) -> Optional[str]:
        """The built-in body in ``locale``, or None when there is none."""
        from lib.prompts.locale import BASE_LOCALE

        if locale == BASE_LOCALE:
            return self.default_body()
        return self.localized_bodies.get(locale)

    def default_bodies(self) -> dict[str, str]:
        from lib.prompts.locale import BASE_LOCALE

        return {BASE_LOCALE: self.default_body(), **self.localized_bodies}

    def variable_names(self) -> list[str]:
        return [v.name for v in self.variables]

    def catalog_entry(self) -> dict:
        """What a reader needs to label this surface's text: its label,
        description and each variable's description in every locale."""
        return {"label": self.label, "description": self.description,
                "variables": {v.name: v.all_descriptions()
                              for v in self.variables}}


_SURFACES: "dict[str, PromptSurface]" = {}


def register_surface(
    surface_id: str,
    *,
    label: str,
    area: str,
    default_body: DefaultBody,
    description: str = "",
    kind: str = "skeleton",
    variables: "tuple[PromptVariable, ...] | list[PromptVariable]" = (),
    applies_to: "tuple[str, ...] | list[str]" = (),
    tags: "tuple[str, ...] | list[str]" = (),
) -> PromptSurface:
    """Register (or replace) a surface. Idempotent by ``surface_id`` so a module
    re-import doesn't stack duplicates."""
    surface = PromptSurface(
        id=surface_id,
        label=label,
        area=area,
        _default_body=default_body,
        description=description,
        kind=kind,
        variables=tuple(variables),
        applies_to=tuple(applies_to),
        tags=tuple(tags),
    )
    _SURFACES[surface_id] = surface
    return surface


def register_localization(
    surface_id: str,
    locale: str,
    *,
    body: str,
    variable_descriptions: "Mapping[str, str] | None" = None,
) -> PromptSurface:
    """Attach a built-in ``locale`` body (and variable descriptions) to an
    already-registered surface."""
    surface = _SURFACES[surface_id]
    descriptions = variable_descriptions or {}
    unknown = set(descriptions) - set(surface.variable_names())
    if unknown:
        raise ValueError(f"{surface_id}: no such variables {sorted(unknown)}")
    variables = tuple(
        replace(v, descriptions={**v.descriptions, locale: descriptions[v.name]})
        if v.name in descriptions else v
        for v in surface.variables)
    localized = replace(surface, variables=variables,
                        localized_bodies={**surface.localized_bodies,
                                          locale: body})
    _SURFACES[surface_id] = localized
    return localized


# SHA-256 of *superseded* default bodies, per surface id. `render_surface`
# prefers the stored row and the seeder only inserts missing slugs, so when a
# default body changes the old seed would silently pin the old prompt forever
# on existing installs. Registering the retired body's hash lets
# `seed_builtin_skeletons` recognise an un-edited stale row (its body still
# hashes to a retired default) and heal it to the current default; a
# user-edited body never matches and is left alone.
_RETIRED_DEFAULT_HASHES: "dict[str, set[str]]" = {}


def register_retired_default(surface_id: str, *, sha256: str) -> None:
    _RETIRED_DEFAULT_HASHES.setdefault(surface_id, set()).add(sha256)


def retired_default_hashes(surface_id: str) -> set[str]:
    _ensure_loaded()
    return _RETIRED_DEFAULT_HASHES.get(surface_id, set())


def get_surface(surface_id: str) -> PromptSurface | None:
    _ensure_loaded()
    return _SURFACES.get(surface_id)


def list_surfaces() -> list[PromptSurface]:
    """All registered surfaces, sorted by area then label."""
    _ensure_loaded()
    return sorted(_SURFACES.values(), key=lambda s: (s.area, s.label))


_loaded = False


def _ensure_loaded() -> None:
    """Import the surface-definition modules on first access so registration is
    lazy (avoids import cycles at package import time)."""
    global _loaded
    if _loaded:
        return
    _loaded = True
    from lib.prompts import surfaces  # noqa: F401  (import side effect: registration)


__all__ = [
    "PromptSurface",
    "PromptVariable",
    "get_surface",
    "list_surfaces",
    "register_localization",
    "register_surface",
    "register_retired_default",
    "retired_default_hashes",
]

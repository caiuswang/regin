"""Which language a prompt is *written* in — orthogonal to the language the
agent is asked to *reply* in (`lib.tasks.output_language`).

A locale names a version of a surface's body. ``en`` is the base every surface
has (the ``prompt_templates.body`` column); any other locale is an optional
translation, built in (``PromptSurface.default_bodies``) or user-edited
(``prompt_template_bodies``).

The locale of a render is ambient: ``using_locale`` pins it for everything
rendered inside the block, so one run's envelope and every block it nests are
written in the same language without threading a parameter through each
block builder.
"""

from __future__ import annotations

import contextvars
from contextlib import contextmanager
from typing import Iterator, Optional

BASE_LOCALE = "en"
ZH_CN = "zh-CN"

# Keyed to the directory names under frontend/src/locales/.
LOCALES: tuple[str, ...] = (BASE_LOCALE, ZH_CN)

LOCALE_LABELS: dict[str, str] = {BASE_LOCALE: "English", ZH_CN: "简体中文"}

# An output language as an operator types it → the locale whose prompt reads
# naturally next to it. Compared after `_norm`, so case and spacing don't
# matter. Extend alongside LOCALES.
_LANGUAGE_ALIASES: dict[str, str] = {
    "简体中文": ZH_CN,
    "中文": ZH_CN,
    "chinese": ZH_CN,
    "zh": ZH_CN,
    "zh-cn": ZH_CN,
    "zh-hans": ZH_CN,
}

_current: contextvars.ContextVar[str] = contextvars.ContextVar(
    "prompt_locale", default=BASE_LOCALE)


def _norm(value: str) -> str:
    return "".join((value or "").split()).lower()


def locale_for_language(language: Optional[str]) -> Optional[str]:
    """The locale an output language implies, or None when it names none."""
    return _LANGUAGE_ALIASES.get(_norm(language or ""))


def normalize_locale(value: Optional[str]) -> Optional[str]:
    """``value`` as a known locale (case-insensitive), else None."""
    wanted = _norm(value or "")
    for locale in LOCALES:
        if locale.lower() == wanted:
            return locale
    return None


def current_locale() -> str:
    return _current.get()


@contextmanager
def using_locale(locale: Optional[str]) -> Iterator[str]:
    """Render everything inside the block in ``locale`` (None → base)."""
    token = _current.set(normalize_locale(locale) or BASE_LOCALE)
    try:
        yield _current.get()
    finally:
        _current.reset(token)


__all__ = [
    "BASE_LOCALE",
    "LOCALES",
    "LOCALE_LABELS",
    "ZH_CN",
    "current_locale",
    "locale_for_language",
    "normalize_locale",
    "using_locale",
]

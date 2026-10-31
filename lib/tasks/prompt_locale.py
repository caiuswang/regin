"""The locale a task run's prompt is written in: the project's pinned one,
else the one its output language implies, else the base.

Orthogonal to `output_language`, which says what language the agent replies
in — a project may pin `en` prompts and still ask for Chinese replies.
"""

from __future__ import annotations

from typing import Optional

from lib.activity_log import get_activity_logger
from lib.orm import SessionLocal
from lib.orm.models.sync import Repo
from lib.prompts.locale import BASE_LOCALE, locale_for_language, normalize_locale
from lib.tasks import output_language

log = get_activity_logger("tasks")

SOURCE_PROJECT = "project"
SOURCE_INFERRED = "inferred"
SOURCE_BASE = "base"


class PromptLocaleError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status
        self.field = "prompt_locale"


def project_prompt_locale(project_id: Optional[int]) -> Optional[str]:
    if project_id is None:
        return None
    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
        return normalize_locale(repo.prompt_locale) if repo else None


def resolve(project_id: Optional[int]) -> tuple[str, str]:
    """(locale, source) for a run filed under `project_id`."""
    pinned = project_prompt_locale(project_id)
    if pinned:
        return pinned, SOURCE_PROJECT
    language, _ = output_language.resolve(project_id)
    inferred = locale_for_language(language)
    if inferred:
        return inferred, SOURCE_INFERRED
    return BASE_LOCALE, SOURCE_BASE


def inferred(project_id: Optional[int]) -> str:
    """What the project would resolve to with no pinned locale."""
    language, _ = output_language.resolve(project_id)
    return locale_for_language(language) or BASE_LOCALE


def set_project_prompt_locale(project_id: int, value) -> Optional[str]:
    """Pin a project's prompt locale; blank / None clears it to inference."""
    if value is not None and not isinstance(value, str):
        raise PromptLocaleError("prompt_locale must be a string")
    cleaned = (value or "").strip()
    locale = normalize_locale(cleaned) if cleaned else None
    if cleaned and locale is None:
        raise PromptLocaleError(f"unknown prompt locale: {cleaned}")
    with SessionLocal() as session:
        repo = session.get(Repo, project_id)
        if repo is None:
            raise PromptLocaleError(f"unknown project: {project_id}", status=404)
        repo.prompt_locale = locale
        session.add(repo)
        session.commit()
    log.write("project_prompt_locale_set", project_id=project_id,
              locale=locale or "")
    return locale

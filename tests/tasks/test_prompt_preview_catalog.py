"""F193 S4 — what a reader needs to label the preview's segments."""

from __future__ import annotations

from lib.orm import SessionLocal
from lib.orm.models.tasks import AgentTask
from lib.prompt_templates import get_template_by_slug, seed_builtin_skeletons
from lib.prompts.surfaces.tasks import LAUNCH_SURFACE_ID
from lib.tasks import run_prompt, store


def _task() -> dict:
    with SessionLocal() as session:
        row = AgentTask(title="t", body="do the thing", status="idea",
                        source="test")
        session.add(row)
        session.commit()
        session.refresh(row)
        task_id = row.id
    return store.get_task(task_id)


def test_catalog_covers_every_segment_surface_in_both_locales(tmp_db):
    preview = run_prompt.preview(_task())
    named = {s["surface"] for s in preview["segments"]}
    assert named <= set(preview["catalog"])
    launch = preview["catalog"][LAUNCH_SURFACE_ID]
    assert launch["label"]
    for variable in {s["variable"] for s in preview["segments"]
                     if s["surface"] == LAUNCH_SURFACE_ID and s["variable"]}:
        descriptions = launch["variables"][variable]
        assert descriptions["en"]
        assert descriptions["zh-CN"]


def test_template_palette_carries_every_locale_description(tmp_db):
    seed_builtin_skeletons()
    template = get_template_by_slug(LAUNCH_SURFACE_ID)
    assert template["variables"]
    for item in template["variables"]:
        assert item["descriptions"]["en"] == item["description"]
        assert item["descriptions"]["zh-CN"]

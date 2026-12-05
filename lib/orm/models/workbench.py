"""A project's workbench layout — which surfaces show, in what order."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import Index, func, text
from sqlmodel import Boolean, Column, Field, Integer, String

from lib.orm.base import Base


class WorkbenchLayout(Base, table=True):
    """One stored `workbench-layout/v1` document. `project_id IS NULL` is the
    global layout every project without a slot of its own reads."""

    __tablename__ = "workbench_layouts"

    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: Optional[int] = Field(
        default=None, sa_column=Column("project_id", Integer))
    layout: str = Field(sa_column=Column("layout", String, nullable=False))
    version: int = Field(sa_column=Column("version", Integer, nullable=False))
    updated_at: str = Field(
        sa_column=Column("updated_at", String, nullable=False))


# One row per scope, the global (NULL) one included: SQLite treats every NULL
# as distinct under a plain UNIQUE (project_id).
Index("uq_workbench_layouts_scope",
      func.coalesce(WorkbenchLayout.__table__.c.project_id, 0), unique=True)


class WorkbenchExtension(Base, table=True):
    """An extension switched on or off for one project, or for all of them
    (`project_id IS NULL`). A project's row beats the global one."""

    __tablename__ = "workbench_extensions"

    id: Optional[int] = Field(default=None, primary_key=True)
    extension_id: str = Field(
        sa_column=Column("extension_id", String, nullable=False))
    project_id: Optional[int] = Field(
        default=None, sa_column=Column("project_id", Integer))
    enabled: bool = Field(sa_column=Column("enabled", Boolean, nullable=False))
    updated_at: str = Field(
        sa_column=Column("updated_at", String, nullable=False))


Index("uq_workbench_extensions_scope",
      WorkbenchExtension.__table__.c.extension_id,
      func.coalesce(WorkbenchExtension.__table__.c.project_id, 0), unique=True)


class ExtensionData(Base, table=True):
    """One key of an extension's store (`ctx.storage`) on one project, or on
    none (`project_id IS NULL`). `value` is a JSON document."""

    __tablename__ = "extension_data"

    id: Optional[int] = Field(default=None, primary_key=True)
    extension_id: str = Field(
        sa_column=Column("extension_id", String, nullable=False))
    project_id: Optional[int] = Field(
        default=None, sa_column=Column("project_id", Integer))
    key: str = Field(sa_column=Column("key", String, nullable=False))
    value: str = Field(sa_column=Column("value", String, nullable=False))
    updated_at: str = Field(
        sa_column=Column("updated_at", String, nullable=False))


Index("uq_extension_data_scope",
      ExtensionData.__table__.c.extension_id,
      func.coalesce(ExtensionData.__table__.c.project_id, 0),
      ExtensionData.__table__.c.key, unique=True)


class Discussion(Base, table=True):
    __tablename__ = "discussions"

    id: Optional[int] = Field(default=None, primary_key=True)
    project_id: int = Field(sa_column=Column(Integer, nullable=False))
    identity: str = Field(sa_column=Column(String, nullable=False))
    origin: str = Field(sa_column=Column(String, nullable=False))
    value: str = Field(sa_column=Column(String, nullable=False))
    updated_at: str = Field(sa_column=Column(String, nullable=False))


Index("uq_discussions_scope", Discussion.__table__.c.project_id,
      Discussion.__table__.c.identity, unique=True)


class DiscussionResult(Base, table=True):
    __tablename__ = "discussion_results"

    run_id: int = Field(primary_key=True)
    discussion_id: int = Field(index=True)
    source_event_id: str
    value: str
    review: str = Field(default="pending")
    feedback: str = Field(default="{}")


__all__ = ["DiscussionTrace", "DiscussionResult", "Discussion", "ExtensionData", "WorkbenchExtension", "WorkbenchLayout"]


class DiscussionTrace(Base, table=True):
    __tablename__ = "discussion_traces"

    trace_id: str = Field(primary_key=True)
    discussion_id: int = Field(foreign_key="discussions.id", index=True)
    ordinal: int
    sealed: bool = Field(default=False, sa_column=Column(
        Boolean, nullable=False, server_default=text("0")))
    context: str = Field(default="[]", sa_column=Column(
        String, nullable=False, server_default=text("'[]'")))


Index("uq_discussion_trace_ordinal", DiscussionTrace.discussion_id,
      DiscussionTrace.ordinal, unique=True)

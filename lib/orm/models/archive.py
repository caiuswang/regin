"""The registry of cold archive packages (`lib/archive`).

A package file under `settings.archive.dir` is only a file; this row is what
says it exists, what it holds and where. `dir` snapshots the archive directory
at registration so a later change of `settings.archive.dir` still resolves the
packages written before it.
"""

from __future__ import annotations

from typing import Optional

from sqlmodel import Column, Field, Integer, Text

from lib.orm.base import Base


class ArchivePackage(Base, table=True):
    __tablename__ = "archive_packages"

    id: Optional[int] = Field(default=None, primary_key=True)
    kind: str = Field(sa_column=Column("kind", Text, nullable=False))
    subject: str = Field(sa_column=Column("subject", Text, nullable=False))
    dir: str = Field(sa_column=Column("dir", Text, nullable=False))
    path: str = Field(sa_column=Column("path", Text, nullable=False))
    sha256: str = Field(sa_column=Column("sha256", Text, nullable=False))
    byte_size: int = Field(sa_column=Column("byte_size", Integer,
                                            nullable=False))
    format: str = Field(sa_column=Column("format", Text, nullable=False))
    schema_revision: str = Field(
        sa_column=Column("schema_revision", Text, nullable=False))
    row_counts_json: str = Field(
        default="{}", sa_column=Column("row_counts_json", Text,
                                       nullable=False))
    created_at: str = Field(sa_column=Column("created_at", Text,
                                             nullable=False))
    restored_at: Optional[str] = Field(
        default=None, sa_column=Column("restored_at", Text))

"""Bounded, transactional transfer of the Notebook v1 documents."""
import json

from sqlalchemy import text


def migrate(connection):
    rows = connection.execute(text(
        "SELECT * FROM extension_data WHERE key LIKE 'notebook-discussion.%'"
    )).mappings().all()
    for row in rows:
        _transfer(connection, row)


def _transfer(connection, row):
    value = json.loads(row["value"])
    identity = row["key"][len("notebook-discussion."):]
    if (value.get("schema") != "notebook-discussion/v1"
            or value.get("id") != identity
            or value.get("projectId") != row["project_id"]
            or row["project_id"] is None):
        raise ValueError("Invalid Notebook discussion; original retained")
    params = dict(project=row["project_id"], identity=identity,
                  origin=row["extension_id"], value=row["value"], updated=row["updated_at"])
    connection.execute(text("""
        INSERT INTO discussions (project_id, identity, origin, value, updated_at)
        VALUES (:project, :identity, :origin, :value, :updated)
        ON CONFLICT(project_id, identity) DO NOTHING
    """), params)
    saved = connection.execute(text("""
        SELECT origin, value FROM discussions
        WHERE project_id = :project AND identity = :identity
    """), params).mappings().one()
    if saved["origin"] != params["origin"] or saved["value"] != params["value"]:
        raise ValueError("Discussion identity conflict; original retained")
    connection.execute(text("DELETE FROM extension_data WHERE id = :id"), {"id": row["id"]})

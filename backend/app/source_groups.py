"""Persist user-selected group scope for imported messages and extraction."""

import hashlib

from .db import utc_now_iso


def group_id(source_type: str, account: str, folder: str) -> str:
    return "grp_" + hashlib.sha256(f"{source_type}\0{account}\0{folder}".encode()).hexdigest()[:24]


def register_group(conn, source_type: str, account: str, folder: str, label: str) -> None:
    if source_type not in {"wechat", "wecom"}:
        return
    if source_type == "wechat" and not folder.endswith("@chatroom"):
        return
    if source_type == "wecom" and not folder.startswith("R:"):
        return
    scope = conn.execute("SELECT 1 FROM group_scopes WHERE source_type=? AND account=?", (source_type, account)).fetchone()
    conn.execute(
        "INSERT INTO source_groups(id,source_type,account,folder,label,selected) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(source_type,account,folder) DO UPDATE SET label=excluded.label",
        (group_id(source_type, account, folder), source_type, account, folder, label, 0 if scope else 1),
    )


def group_allowed(conn, source_type: str, account: str, folder: str) -> bool:
    if source_type not in {"wechat", "wecom"}:
        return True
    scope = conn.execute("SELECT 1 FROM group_scopes WHERE source_type=? AND account=?", (source_type, account)).fetchone()
    if scope is None:
        return True
    row = conn.execute("SELECT selected FROM source_groups WHERE source_type=? AND account=? AND folder=?", (source_type, account, folder)).fetchone()
    return row is not None and bool(row[0])


def list_groups(conn) -> list[dict]:
    rows = conn.execute(
        "SELECT source_type,account,folder,MAX(channel_label) AS label FROM sources "
        "WHERE source_type IN ('wechat','wecom') GROUP BY source_type,account,folder"
    ).fetchall()
    for row in rows:
        register_group(conn, row["source_type"], row["account"], row["folder"], row["label"])
    conn.commit()
    return [dict(row) for row in conn.execute(
        "SELECT g.id,g.source_type,g.label,g.selected,COUNT(s.id) AS message_count "
        "FROM source_groups g LEFT JOIN sources s ON s.source_type=g.source_type AND s.account=g.account AND s.folder=g.folder "
        "GROUP BY g.id ORDER BY g.source_type,g.label,g.id"
    )]


def save_groups(conn, selected: list[str]) -> list[dict]:
    groups = list_groups(conn)
    known = {group["id"] for group in groups}
    if len(selected) != len(set(selected)) or set(selected) - known:
        raise ValueError("群列表已变化，请重新读取后选择")
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("INSERT OR IGNORE INTO group_scopes(source_type,account) SELECT DISTINCT source_type,account FROM source_groups")
        conn.execute("UPDATE source_groups SET selected=0")
        conn.executemany("UPDATE source_groups SET selected=1 WHERE id=?", [(value,) for value in selected])
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    return list_groups(conn)


def list_groups_for_account(conn, source_type: str, account: str) -> list[dict]:
    return [dict(row) for row in conn.execute(
        "SELECT g.id,g.source_type,g.account,g.label,g.selected,COUNT(s.id) AS message_count "
        "FROM source_groups g LEFT JOIN sources s ON s.source_type=g.source_type AND s.account=g.account AND s.folder=g.folder "
        "WHERE g.source_type=? AND g.account=? GROUP BY g.id ORDER BY g.label,g.id",
        (source_type, account),
    )]


def save_groups_for_source(
    conn,
    source_type: str,
    account: str,
    selected: list[str],
    *,
    expected_revision: int | None = None,
) -> list[dict] | tuple[list[dict], int]:
    """Persist one Agent source scope and optionally advance its config revision.

    The optional revision check and bump live in the same transaction as the
    group updates. This prevents a confirmation from reusing a scope that was
    changed concurrently, while leaving the legacy page-level helper unchanged.
    """
    groups = list_groups_for_account(conn, source_type, account)
    known = {group["id"] for group in groups}
    if len(selected) != len(set(selected)) or set(selected) - known:
        raise ValueError("群列表已变化，请重新读取后选择")
    conn.execute("BEGIN IMMEDIATE")
    try:
        new_revision = None
        if expected_revision is not None:
            row = conn.execute(
                "SELECT revision FROM local_source_connections WHERE source_type=?",
                (source_type,),
            ).fetchone()
            if row is None or row["revision"] != expected_revision:
                raise ValueError("配置版本已变化，请重新读取来源")
        conn.execute("INSERT OR IGNORE INTO group_scopes(source_type,account) VALUES (?,?)", (source_type, account))
        conn.execute("UPDATE source_groups SET selected=0 WHERE source_type=? AND account=?", (source_type, account))
        conn.executemany("UPDATE source_groups SET selected=1 WHERE id=?", [(value,) for value in selected])
        if expected_revision is not None:
            new_revision = expected_revision + 1
            conn.execute(
                "UPDATE local_source_connections SET revision=?,updated_at=? WHERE source_type=?",
                (new_revision, utc_now_iso(), source_type),
            )
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    result = list_groups_for_account(conn, source_type, account)
    return (result, new_revision) if expected_revision is not None else result

"""版本族提议：识别 LAB_NOTE_*、*_V2/V8/V17、*_YYYYMMDD 命名。

只写入 family_proposals 表并输出提议；不自动修改卡片状态、资产 family_id。
确认函数仅在用户显式调用时生效。
"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from pathlib import PurePosixPath

VERSION_RE = re.compile(r"^(?P<base>.+?)[_-][Vv](?P<ver>\d+)$")
DATE_RE = re.compile(r"^(?P<base>.+?)[_-](?P<date>\d{8})$")
LAB_NOTE_RE = re.compile(r"^LAB_NOTE(?:_(?P<rest>.+))?$")
EXT_SUFFIX_RE = re.compile(r"\.(?:[A-Za-z0-9]{1,6})(?:\.gz)?$")


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _strip_ext(name: str) -> str:
    return EXT_SUFFIX_RE.sub("", name)


def parse_version_name(raw_name: str) -> tuple[str, int, str] | None:
    """解析命名，返回 (family, order_key, rule)；无法归族返回 None。"""
    name = raw_name.strip()
    if not name:
        return None
    match = LAB_NOTE_RE.match(name)
    if match:
        rest = match.group("rest") or ""
        ver = re.search(r"(?:^|[_-])[Vv](\d+)$", rest)
        if ver:
            return "LAB_NOTE", int(ver.group(1)), "lab_note"
        date = re.search(r"(?:^|[_-])(\d{8})$", rest)
        if date:
            return "LAB_NOTE", int(date.group(1)), "lab_note"
        return "LAB_NOTE", 0, "lab_note"
    match = VERSION_RE.match(name)
    if match:
        return match.group("base"), int(match.group("ver")), "version"
    match = DATE_RE.match(name)
    if match:
        digits = match.group("date")
        if len(digits) == 8 and digits[:2] in {"19", "20"}:
            return match.group("base"), int(digits), "date"
    return None


def _collect_names(conn: sqlite3.Connection, project_id: int) -> set[str]:
    names: set[str] = set()
    for row in conn.execute(
        "SELECT rel_path FROM assets WHERE project_id=? AND exists_flag=1",
        (project_id,),
    ):
        rel = row["rel_path"].replace("\\", "/")
        parts = PurePosixPath(rel).parts
        if not parts:
            continue
        if len(parts) > 1:
            names.add(parts[0])
        names.add(_strip_ext(parts[-1]))
    card_rows = conn.execute(
        "SELECT title, source_path FROM cards WHERE project_id=?", (project_id,)
    )
    for row in card_rows:
        if row["title"]:
            names.add(row["title"].strip())
        if row["source_path"]:
            rel = row["source_path"].replace("\\", "/")
            parts = PurePosixPath(rel).parts
            if parts:
                names.add(_strip_ext(parts[-1]))
                if len(parts) > 1:
                    names.add(parts[0])
    return names


def propose_families(conn: sqlite3.Connection, project_id: int) -> list[dict]:
    """生成版本族提议并幂等写入 family_proposals（state=proposed）。"""
    groups: dict[str, dict[int, str]] = {}
    for name in _collect_names(conn, project_id):
        parsed = parse_version_name(name)
        if not parsed:
            continue
        family, key, _rule = parsed
        groups.setdefault(family, {})
        # 同序号保留较短/字典序靠前的名字，避免重复噪音
        existing = groups[family].get(key)
        if existing is None or len(name) < len(existing):
            groups[family][key] = name

    proposals: list[dict] = []
    for family, keyed in sorted(groups.items()):
        if len(keyed) < 2:
            continue
        ordered = [keyed[k] for k in sorted(keyed)]
        supersedes = [
            {"newer": ordered[i], "older": ordered[i - 1]}
            for i in range(1, len(ordered))
        ]
        rule = "按版本号/日期升序，后者取代前者"
        members_json = json.dumps(ordered, ensure_ascii=False)
        successor = ordered[-1]
        exists = conn.execute(
            "SELECT id FROM family_proposals WHERE name=? AND members_json=? "
            "AND successor=? AND state='proposed'",
            (family, members_json, successor),
        ).fetchone()
        proposal_id = int(exists["id"]) if exists else None
        if proposal_id is None:
            cur = conn.execute(
                "INSERT INTO family_proposals(name, rule, members_json, successor, "
                "created_at, state) VALUES (?, ?, ?, ?, ?, 'proposed')",
                (family, rule, members_json, successor, _now()),
            )
            proposal_id = int(cur.lastrowid)
        proposals.append(
            {
                "id": proposal_id,
                "name": family,
                "rule": rule,
                "members": ordered,
                "successor": successor,
                "supersedes": supersedes,
            }
        )
    conn.commit()
    return proposals


def list_proposals(conn: sqlite3.Connection, state: str = "proposed") -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM family_proposals WHERE state=? ORDER BY id", (state,)
    ).fetchall()
    return [
        {
            "id": row["id"],
            "name": row["name"],
            "rule": row["rule"],
            "members": json.loads(row["members_json"]),
            "successor": row["successor"],
            "state": row["state"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]


def confirm_proposal(conn: sqlite3.Connection, proposal_id: int) -> int:
    """用户显式确认提议：建立 families 记录并回填资产 family_id，不改卡片状态。"""
    row = conn.execute(
        "SELECT * FROM family_proposals WHERE id=?", (proposal_id,)
    ).fetchone()
    if row is None:
        raise KeyError(f"版本族提议不存在: {proposal_id}")
    members = json.loads(row["members_json"])
    now = _now()
    fam = conn.execute("SELECT id FROM families WHERE name=?", (row["name"],)).fetchone()
    if fam is None:
        fam_id = int(
            conn.execute(
                "INSERT INTO families(name, rule, confirmed_by_user, created_at) "
                "VALUES (?, ?, 1, ?)",
                (row["name"], row["rule"], now),
            ).lastrowid
        )
    else:
        fam_id = int(fam["id"])
        conn.execute(
            "UPDATE families SET confirmed_by_user=1, rule=? WHERE id=?",
            (row["rule"], fam_id),
        )
    for name in members:
        conn.execute(
            "UPDATE assets SET family_id=? "
            "WHERE rel_path LIKE ? OR rel_path LIKE ? OR rel_path LIKE ?",
            (fam_id, name + "/%", name, name + ".%"),
        )
    conn.execute(
        "UPDATE family_proposals SET state='confirmed' WHERE id=?", (proposal_id,)
    )
    conn.commit()
    return fam_id


def reject_proposal(conn: sqlite3.Connection, proposal_id: int) -> None:
    conn.execute(
        "UPDATE family_proposals SET state='rejected' WHERE id=? AND state='proposed'",
        (proposal_id,),
    )
    conn.commit()

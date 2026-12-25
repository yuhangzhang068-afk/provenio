"""可撤销动作：把绑定/裁决的前后快照追加到 audit_log，支持撤销与重做。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_undo(
    conn, label: str, *, before: dict[str, Any], after: dict[str, Any], commit: bool = True
) -> int:
    cur = conn.execute(
        "INSERT INTO audit_log(entity_type, entity_id, action, detail_json, created_at)"
        " VALUES ('undo_action', 0, 'undoable', ?, ?)",
        (
            json.dumps({"label": label, "before": before, "after": after}, ensure_ascii=False),
            _now(),
        ),
    )
    if commit:
        conn.commit()
    return int(cur.lastrowid)


def _apply_snapshot(conn, snapshot: dict[str, Any]) -> None:
    for item in snapshot.get("claims", []):
        conn.execute(
            "UPDATE manuscript_claims SET status=?, stale_reason=?, updated_at=? WHERE id=?",
            (item["status"], item.get("stale_reason"), _now(), int(item["id"])),
        )
    for item in snapshot.get("cards", []):
        conn.execute(
            "UPDATE cards SET status=?, updated_at=? WHERE id=?",
            (item["status"], _now(), int(item["id"])),
        )


def _states(conn) -> tuple[dict[int, str], list[dict[str, Any]]]:
    rows = conn.execute(
        "SELECT id, action, detail_json FROM audit_log"
        " WHERE entity_type='undo_action' OR (entity_type='undo_control') ORDER BY id"
    ).fetchall()
    state: dict[int, str] = {}
    actions: list[dict[str, Any]] = []
    for row in rows:
        detail = json.loads(row["detail_json"] or "{}")
        if row["action"] == "undoable":
            state[int(row["id"])] = "applied"
            actions.append(
                {"id": int(row["id"]), "label": detail.get("label", ""), "state": "applied"}
            )
        elif row["action"] in ("undo", "redo"):
            target = int(detail.get("target_id", 0))
            state[target] = "undone" if row["action"] == "undo" else "applied"
            for item in actions:
                if item["id"] == target:
                    item["state"] = state[target]
    return state, actions


def list_actions(conn, limit: int = 20) -> list[dict[str, Any]]:
    _, actions = _states(conn)
    return list(reversed(actions[-limit:]))


def undo_last(conn) -> dict[str, Any] | None:
    state, actions = _states(conn)
    for item in reversed(actions):
        if state.get(item["id"]) != "applied":
            continue
        row = conn.execute(
            "SELECT detail_json FROM audit_log WHERE id=?", (item["id"],)
        ).fetchone()
        detail = json.loads(row["detail_json"] or "{}")
        _apply_snapshot(conn, detail.get("before", {}))
        conn.execute(
            "INSERT INTO audit_log(entity_type, entity_id, action, detail_json, created_at)"
            " VALUES ('undo_control', ?, 'undo', ?, ?)",
            (item["id"], json.dumps({"target_id": item["id"]}), _now()),
        )
        conn.commit()
        return {"ok": True, "action": "undo", "target_id": item["id"], "label": item["label"]}
    return None


def redo_last(conn) -> dict[str, Any] | None:
    state, actions = _states(conn)
    for item in reversed(actions):
        if state.get(item["id"]) != "undone":
            continue
        row = conn.execute(
            "SELECT detail_json FROM audit_log WHERE id=?", (item["id"],)
        ).fetchone()
        detail = json.loads(row["detail_json"] or "{}")
        _apply_snapshot(conn, detail.get("after", {}))
        conn.execute(
            "INSERT INTO audit_log(entity_type, entity_id, action, detail_json, created_at)"
            " VALUES ('undo_control', ?, 'redo', ?, ?)",
            (item["id"], json.dumps({"target_id": item["id"]}), _now()),
        )
        conn.commit()
        return {"ok": True, "action": "redo", "target_id": item["id"], "label": item["label"]}
    return None

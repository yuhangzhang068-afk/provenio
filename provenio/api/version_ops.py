"""版本族：终稿/被取代一键标记、依据记录与下游数字「可能过期」（S5 Track A）。"""

from __future__ import annotations

import json
import re
import sqlite3
from datetime import UTC, datetime
from typing import Any

from provenio.registry.families import parse_version_name

SPACE_VERSION_RE = re.compile(r"^(?P<base>.+?)[\s_-]+[Vv](?P<ver>\d+)$")


class VersionFamilyError(ValueError):
    """版本族操作失败（中文消息可直接展示）。"""


def _now() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _parse_title(title: str) -> tuple[str, int, str] | None:
    raw = (title or "").strip()
    if not raw:
        return None
    parsed = parse_version_name(raw)
    if parsed:
        return parsed
    match = SPACE_VERSION_RE.match(raw)
    if match:
        return match.group("base").strip(), int(match.group("ver")), "version"
    match_date = re.match(r"^(?P<base>.+?)[\s_-]+(?P<date>20\d{6})$", raw)
    if match_date:
        return match_date.group("base").strip(), int(match_date.group("date")), "date"
    return None


def _card_family_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT id, kind, title, status, source_path, updated_at, confirmed_by_user"
        " FROM cards WHERE kind IN ('result','claim','report','note','handoff','table','script')"
        " ORDER BY id"
    ).fetchall()
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        parsed = _parse_title(str(row["title"] or ""))
        if not parsed:
            continue
        base, order_key, rule = parsed
        groups.setdefault(base.strip(), []).append(
            {
                "member_type": "card",
                "card_id": int(row["id"]),
                "title": row["title"],
                "kind": row["kind"],
                "status": row["status"],
                "version_key": order_key,
                "rule": rule,
                "updated_at": row["updated_at"],
                "source_path": row["source_path"] or "",
            }
        )
    out: list[dict[str, Any]] = []
    for name, members in sorted(groups.items()):
        members.sort(key=lambda m: (m["version_key"], m["card_id"]))
        explicit_final = next((m for m in members if m["status"] == "final"), None)
        suggested = explicit_final or members[-1]
        for member in members:
            member["is_final"] = int(member["card_id"]) == int(suggested["card_id"])
            member["is_superseded"] = member["status"] == "superseded"
        out.append(
            {
                "name": name,
                "source": "cards",
                "rule": members[0]["rule"] if members else "version",
                "members": members,
                "final_card_id": int(explicit_final["card_id"]) if explicit_final else None,
                "suggested_card_id": int(suggested["card_id"]),
                "state": "confirmed" if explicit_final else "proposed",
                "basis": "",
            }
        )
    return out


def _asset_family_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for row in conn.execute(
        "SELECT * FROM family_proposals WHERE state IN ('proposed','confirmed') ORDER BY id"
    ).fetchall():
        try:
            members = json.loads(row["members_json"] or "[]")
        except json.JSONDecodeError:
            members = []
        members = [str(m) for m in members]
        successor = row["successor"] or (members[-1] if members else "")
        out.append(
            {
                "name": row["name"],
                "source": "assets",
                "proposal_id": int(row["id"]),
                "rule": row["rule"] or "",
                "state": row["state"],
                "basis": "",
                "final_card_id": None,
                "suggested_card_id": None,
                "members": [
                    {
                        "member_type": "asset",
                        "name": member,
                        "title": member,
                        "version_key": index,
                        "is_final": member == successor,
                        "is_superseded": member != successor,
                    }
                    for index, member in enumerate(members)
                ],
            }
        )
    return out


def list_version_families(conn: sqlite3.Connection) -> dict[str, Any]:
    card_fams = _card_family_rows(conn)
    names = {item["name"] for item in card_fams}
    asset_fams = [item for item in _asset_family_rows(conn) if item["name"] not in names]
    # 没有版本号后缀但已经人工确认的族也列出来，方便查看依据
    for row in conn.execute("SELECT * FROM families ORDER BY id").fetchall():
        if row["name"] in names or any(a["name"] == row["name"] for a in asset_fams):
            continue
        asset_fams.append(
            {
                "name": row["name"],
                "source": "assets",
                "rule": row["rule"] or "",
                "state": "confirmed",
                "basis": "",
                "final_card_id": None,
                "suggested_card_id": None,
                "members": [],
            }
        )
    stale_by_ms = _stale_claims_by_family(conn)
    items = card_fams + asset_fams
    for item in items:
        item["stale_numbers"] = stale_by_ms.get(item["name"], 0)
        cards = [m for m in item["members"] if m.get("member_type") == "card"]
        item["member_count"] = len(item["members"])
        item["card_count"] = len(cards)
    return {
        "count": len(items),
        "items": items,
        "proposed_count": sum(1 for i in items if i.get("state") == "proposed"),
        "stale_total": sum(i.get("stale_numbers", 0) for i in items),
    }


def _stale_claims_by_family(conn: sqlite3.Connection) -> dict[str, int]:
    counts: dict[str, int] = {}
    rows = conn.execute(
        "SELECT m.title, COUNT(*) AS n FROM manuscript_claims c"
        " JOIN manuscripts m ON m.id = c.manuscript_id"
        " WHERE c.status = 'stale' GROUP BY m.id"
    ).fetchall()
    for row in rows:
        parsed = _parse_title(str(row["title"] or ""))
        key = parsed[0] if parsed else str(row["title"] or "")
        counts[key] = counts.get(key, 0) + int(row["n"])
    return counts


def _mark_dependent_numbers_stale(
    conn: sqlite3.Connection, family_name: str, final_title: str, superseded_titles: list[str]
) -> int:
    now = _now()
    updated = 0
    for manuscript in conn.execute("SELECT id, title FROM manuscripts").fetchall():
        parsed = _parse_title(str(manuscript["title"] or ""))
        in_family = (parsed and parsed[0].strip() == family_name) or manuscript[
            "title"
        ] in superseded_titles
        if not in_family or manuscript["title"] == final_title:
            continue
        reason = (
            f"版本族「{family_name}」终稿已改为「{final_title}」，"
            "此数字属于被取代版本，可能过期，请重新核对"
        )
        cur = conn.execute(
            "UPDATE manuscript_claims SET status='stale', stale_reason=?, updated_at=?"
            " WHERE manuscript_id=? AND status='confirmed'",
            (reason, now, int(manuscript["id"])),
        )
        changed = cur.rowcount
        if changed:
            updated += changed
            conn.execute(
                "INSERT INTO binding_events(ts, manuscript_id, claim_id, action, detail_json)"
                " VALUES (?,?,?,?,?)",
                (
                    now,
                    int(manuscript["id"]),
                    None,
                    "stale",
                    json.dumps(
                        {
                            "reason": reason,
                            "family": family_name,
                            "final_title": final_title,
                            "trigger": "version_family",
                        },
                        ensure_ascii=False,
                    ),
                ),
            )
    conn.commit()
    return updated


def mark_final(
    conn: sqlite3.Connection,
    family_name: str,
    *,
    card_id: int | None = None,
    asset_name: str | None = None,
    basis: str = "",
) -> dict[str, Any]:
    """一键标记终稿：目标设为 final，同族其余版本设为 superseded；下游数字标可能过期。"""
    families = list_version_families(conn)["items"]
    family = next((item for item in families if item["name"] == family_name), None)
    if family is None:
        raise VersionFamilyError(f"找不到版本族：{family_name}")
    now = _now()
    basis_text = (basis or "").strip()
    stale_changed = 0
    superseded_titles: list[str] = []
    final_title = ""
    if family["source"] == "cards":
        cards = [m for m in family["members"] if m.get("member_type") == "card"]
        if card_id is None:
            raise VersionFamilyError("请指定要标为终稿的版本")
        target = next((c for c in cards if int(c["card_id"]) == int(card_id)), None)
        if target is None:
            raise VersionFamilyError("所选版本不在该版本族中")
        final_title = str(target["title"])
        before_cards = [
            {"id": int(card["card_id"]), "status": str(card.get("status") or "draft")}
            for card in cards
        ]
        for card in cards:
            if int(card["card_id"]) == int(card_id):
                conn.execute(
                    "UPDATE cards SET status='final', confirmed_by_user=1, updated_at=? WHERE id=?",
                    (now, int(card["card_id"])),
                )
            else:
                superseded_titles.append(str(card["title"]))
                conn.execute(
                    "UPDATE cards SET status='superseded', confirmed_by_user=1,"
                    " updated_at=? WHERE id=?",
                    (now, int(card["card_id"])),
                )
        # 记录依据（写入 final 卡片的摘要尾部/审计日志）
        conn.execute(
            "INSERT INTO audit_log(entity_type, entity_id, action, detail_json, created_at)"
            " VALUES (?,?,?,?,?)",
            (
                "version_family",
                int(card_id),
                "mark_final",
                json.dumps(
                    {
                        "family": family_name,
                        "final_title": final_title,
                        "superseded": superseded_titles,
                        "basis": basis_text,
                    },
                    ensure_ascii=False,
                ),
                now,
            ),
        )
        conn.commit()
        before_claims: dict[int, dict] = {}
        for m in conn.execute("SELECT id, title FROM manuscripts").fetchall():
            parsed = _parse_title(str(m["title"] or ""))
            in_family = (
                str(m["title"]) in superseded_titles
                or bool(parsed) and parsed[0].strip() == family_name
            )
            if in_family:
                for c in conn.execute(
                    "SELECT id, status, stale_reason FROM manuscript_claims WHERE manuscript_id=?",
                    (int(m["id"]),),
                ).fetchall():
                    before_claims[int(c["id"])] = {
                        "id": int(c["id"]),
                        "status": c["status"],
                        "stale_reason": c["stale_reason"],
                    }
        stale_changed = _mark_dependent_numbers_stale(
            conn, family_name, final_title, superseded_titles
        )
        after_claims = []
        for cid in before_claims:
            rowc = conn.execute(
                "SELECT status, stale_reason FROM manuscript_claims WHERE id=?", (cid,)
            ).fetchone()
            if rowc:
                after_claims.append(
                    {"id": cid, "status": rowc["status"], "stale_reason": rowc["stale_reason"]}
                )
        after_cards = [
            {
                "id": int(card["card_id"]),
                "status": "final" if int(card["card_id"]) == int(card_id) else "superseded",
            }
            for card in cards
        ]
        from provenio.api.undo_ops import record_undo

        record_undo(
            conn,
            f"版本族「{family_name}」终稿 → {final_title}",
            before={"cards": before_cards, "claims": list(before_claims.values())},
            after={"cards": after_cards, "claims": after_claims},
        )
    else:
        proposal_id = family.get("proposal_id")
        if proposal_id is None:
            raise VersionFamilyError("该版本族没有可编辑的成员提议")
        row = conn.execute(
            "SELECT members_json FROM family_proposals WHERE id=?", (int(proposal_id),)
        ).fetchone()
        members = json.loads(row["members_json"] or "[]") if row else []
        chosen = asset_name or (members[-1] if members else "")
        if chosen not in members:
            raise VersionFamilyError("所选资产不在该版本族中")
        final_title = chosen
        conn.execute(
            "UPDATE family_proposals SET successor=?, state='confirmed' WHERE id=?",
            (chosen, int(proposal_id)),
        )
        existing = conn.execute("SELECT id FROM families WHERE name=?", (family_name,)).fetchone()
        if existing is None:
            fam_id = conn.execute(
                "INSERT INTO families(name, rule, confirmed_by_user, created_at) VALUES (?,?,1,?)",
                (family_name, family.get("rule") or "", now),
            ).lastrowid
        else:
            fam_id = existing["id"]
            conn.execute("UPDATE families SET confirmed_by_user=1 WHERE id=?", (fam_id,))
        for member in members:
            conn.execute(
                "UPDATE assets SET family_id=?"
                " WHERE rel_path LIKE ? OR rel_path LIKE ? OR rel_path LIKE ?",
                (fam_id, f"{member}/%", member, f"{member}.%"),
            )
        conn.commit()
        superseded_titles = [m for m in members if m != chosen]
        stale_changed = _mark_dependent_numbers_stale(
            conn, family_name, final_title, superseded_titles
        )
    return {
        "ok": True,
        "family": family_name,
        "final": final_title,
        "superseded": superseded_titles,
        "basis": basis_text,
        "stale_numbers_marked": stale_changed,
        "family_state": "confirmed",
    }

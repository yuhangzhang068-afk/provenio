"""Provenio 命令行接口：studio 的 scan/import/search/show/status/link/reconcile/export。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from provenio.registry.families import list_proposals, propose_families
from provenio.registry.importer import import_workspace
from provenio.registry.migrations import init_db
from provenio.registry.queries import add_link, get_card, provenance, status_of
from provenio.registry.repository import now_iso, upsert_card
from provenio.registry.scan_config import scan_configured_roots
from provenio.registry.scanner import scan_root
from provenio.registry.search import search

DEFAULT_DB = "registry.db"
VALID_RELS = ("derived_from", "uses", "cites", "supersedes", "binds_to", "verified_by")


def _open_db(db_path: str):
    path = Path(db_path)
    if path.parent and str(path.parent) not in ("", "."):
        path.parent.mkdir(parents=True, exist_ok=True)
    return init_db(path)


def _project_id(conn, name: str | None) -> int | None:
    if not name:
        return None
    row = conn.execute("SELECT id FROM projects WHERE name=?", (name,)).fetchone()
    if row is None:
        raise SystemExit(f"项目不存在: {name}")
    return int(row["id"])


def cmd_scan(args) -> int:
    conn = _open_db(args.db)
    stats = scan_root(
        conn,
        args.root,
        project_name=args.project,
        ignore_globs=args.ignore or None,
        volume_uuid=args.volume_uuid,
        mount_hint=args.mount_hint,
    )
    conn.close()
    print(json.dumps(stats.to_dict(), ensure_ascii=False))
    return 0


def cmd_scan_config(args) -> int:
    conn = _open_db(args.db)
    result = scan_configured_roots(
        conn, args.config, project=args.project, force_cold=args.force_cold
    )
    conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_import(args) -> int:
    conn = _open_db(args.db)
    result = import_workspace(conn, Path(args.root), project_name=args.project)
    conn.close()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def cmd_search(args) -> int:
    conn = _open_db(args.db)
    pid = _project_id(conn, args.project)
    results = search(
        conn,
        args.query,
        kind=args.kind,
        status=args.status,
        limit=args.limit,
        project_id=pid,
    )
    conn.close()
    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    else:
        if not results:
            print("无结果")
        for item in results:
            if item.get("result_type") == "file":
                print(
                    f"文件 {item['name']} [{item['kind']}] "
                    f"({item['matched_table']}, score={item['score']})"
                )
                print(f"  路径: {item['path']}")
                continue
            print(
                f"#{item['card_id']} [{item['status']}/{item['kind']}] {item['title']} "
                f"({item['matched_table']}, score={item['score']})"
            )
            print(f"  路径: {item['source_path'] or '-'}")
            if item["snippet"]:
                print(f"  片段: {item['snippet']}")
    return 0


def cmd_show(args) -> int:
    conn = _open_db(args.db)
    card = get_card(conn, args.card_id)
    if card is None:
        conn.close()
        print(f"卡片不存在: {args.card_id}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(card, ensure_ascii=False, indent=2))
    else:
        print(f"#{card['id']} {card['title']}")
        print(f"kind={card['kind']} status={card['status']} created_by={card['created_by']}")
        print(f"source_path={card['source_path'] or '-'}")
        print(f"summary={card['summary']}")
        if card.get("extra"):
            print("extra=" + json.dumps(card["extra"], ensure_ascii=False))
        if args.provenance:
            prov = provenance(conn, args.card_id)
            print(json.dumps(prov, ensure_ascii=False, indent=2))
    conn.close()
    return 0


def cmd_status(args) -> int:
    conn = _open_db(args.db)
    pid = _project_id(conn, args.project)
    info = status_of(conn, pid)
    conn.close()
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        print(
            f"卡片 {info['cards_total']}（终稿 {info['finals']} / 草稿 {info['drafts']} / "
            f"未认领 {info['unclaimed']}）"
        )
        print(
            f"资产 {info['assets_existing']}/{info['assets_total']} 在线；"
            f"孤儿资产 {info['orphan_assets']}"
        )
        print(f"未核验数字 {info['unverified_numbers']}；版本族提议 {info['family_proposals']}")
        print(f"离线卷 {info['offline_volumes']}")
    return 0


def cmd_register(args) -> int:
    sources = None
    if args.sources_json:
        try:
            sources = json.loads(args.sources_json)
        except json.JSONDecodeError as exc:
            print(f"sources-json 不是合法 JSON: {exc}", file=sys.stderr)
            return 2
    conn = _open_db(args.db)
    pid = _project_id(conn, args.project)
    if pid is None:
        conn.close()
        print("必须提供 --project", file=sys.stderr)
        return 2
    try:
        card_id = upsert_card(
            conn,
            pid,
            kind=args.kind,
            title=args.title,
            summary=args.summary or "",
            question=args.question or "",
            status=args.status,
            thesis_ref=args.thesis_ref,
            created_by="cli",
            source_ref=args.source_ref,
            source_path=args.source_path,
            confirmed_by_user=0,
            number_sources=sources,
        )
    except Exception as exc:
        conn.close()
        print(f"登记失败: {exc}", file=sys.stderr)
        return 1
    card = get_card(conn, card_id)
    conn.close()
    if args.json:
        print(json.dumps(card, ensure_ascii=False, indent=2))
    else:
        print(f"已登记卡片 #{card_id}: {args.title}")
        for num in card.get("numbers", []):
            state = "已核验" if num["verified"] else "未核验"
            pointer = num["verified"] and num["source_pointer"]
            print(f"  数字 {num['value_text']}: {state} {pointer}")
    return 0


def cmd_link(args) -> int:
    if args.rel not in VALID_RELS:
        print(f"非法关系: {args.rel}（允许：{', '.join(VALID_RELS)}）", file=sys.stderr)
        return 2
    conn = _open_db(args.db)
    try:
        link_id = add_link(conn, args.src_type, args.src_id, args.dst_type, args.dst_id, args.rel)
    except Exception as exc:  # sqlite 约束或重复
        conn.close()
        print(f"建立关联失败: {exc}", file=sys.stderr)
        return 1
    conn.close()
    print(f"已建立关联 #{link_id}: {args.src_type}:{args.src_id} -[{args.rel}]-> "
          f"{args.dst_type}:{args.dst_id}")
    return 0


def _ingest_inbox_file(conn, path: Path) -> int:
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        json.loads(line)
        conn.execute(
            "INSERT INTO inbox(ts, agent, payload_json, state) VALUES (?, ?, ?, 'pending')",
            (now_iso(), "cli", line),
        )
        count += 1
    conn.commit()
    return count


def cmd_reconcile(args) -> int:
    conn = _open_db(args.db)
    ingested = 0
    if args.file:
        ingested = _ingest_inbox_file(conn, Path(args.file))
    accepted = 0
    pending = conn.execute("SELECT * FROM inbox WHERE state='pending' ORDER BY id").fetchall()
    for row in pending:
        try:
            payload = json.loads(row["payload_json"])
            if not isinstance(payload, dict):
                raise ValueError("payload 不是 JSON 对象")
            pid = payload.get("project_id")
            if pid is None:
                project = payload.get("project")
                if not project:
                    raise ValueError("缺少 project 或 project_id")
                pid_row = conn.execute(
                    "SELECT id FROM projects WHERE name=?", (project,)
                ).fetchone()
                if pid_row is None:
                    raise ValueError(f"项目不存在: {project}")
                pid = pid_row["id"]
            sources = payload.get("sources")
            upsert_card(
                conn,
                int(pid),
                kind=payload.get("kind", "result"),
                title=payload.get("title") or "未命名登记",
                summary=payload.get("summary", ""),
                body=payload.get("body", ""),
                question=payload.get("question", ""),
                status=payload.get("status", "unclaimed"),
                thesis_ref=payload.get("thesis_ref"),
                created_by=payload.get("created_by") or row["agent"] or "agent",
                source_ref=payload.get("source_ref") or f"inbox:{row['id']}",
                source_path=payload.get("source_path"),
                confirmed_by_user=0,
                extra=payload.get("extra") or {},
                number_sources=sources,
            )
            conn.execute("UPDATE inbox SET state='accepted' WHERE id=?", (row["id"],))
            accepted += 1
        except Exception as exc:
            conn.execute("UPDATE inbox SET state='rejected' WHERE id=?", (row["id"],))
            print(f"收件箱 #{row['id']} 拒绝: {exc}", file=sys.stderr)
    conn.commit()
    proposals = []
    if args.propose_families:
        projects = conn.execute("SELECT id FROM projects").fetchall()
        for proj in projects:
            proposals.extend(propose_families(conn, int(proj["id"])))
        proposals = list_proposals(conn)
    result = {"ingested": ingested, "accepted": accepted, "proposals": proposals}
    conn.close()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"收件箱：导入 {ingested} 行，接受 {accepted} 条")
        for p in proposals:
            print(f"版本族提议 #{p['id']} {p['name']}: {p['members']} -> {p['successor']}")
    return 0


def cmd_export(args) -> int:
    conn = _open_db(args.db)
    pid = _project_id(conn, args.project)
    tables = {
        "cards": "SELECT * FROM cards",
        "links": "SELECT * FROM links",
        "card_assets": "SELECT * FROM card_assets",
        "families": "SELECT * FROM families",
        "family_proposals": "SELECT * FROM family_proposals",
        "card_numbers": "SELECT * FROM card_numbers",
    }
    payload: dict = {}
    for name, sql in tables.items():
        if pid is not None and name in {"cards", "card_assets", "card_numbers"}:
            if name == "cards":
                rows = conn.execute(sql + " WHERE project_id=?", (pid,)).fetchall()
            elif name == "card_assets":
                rows = conn.execute(
                    "SELECT ca.* FROM card_assets ca JOIN cards c ON c.id=ca.card_id "
                    "WHERE c.project_id=?",
                    (pid,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT n.* FROM card_numbers n JOIN cards c ON c.id=n.card_id "
                    "WHERE c.project_id=?",
                    (pid,),
                ).fetchall()
        else:
            rows = conn.execute(sql).fetchall()
        payload[name] = [dict(r) for r in rows]
    conn.close()
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"已导出到 {args.out}")
    else:
        print(text)
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="studio", description="Provenio 科研档案库命令行")
    parser.add_argument("--db", default=DEFAULT_DB, help=f"档案库路径（默认 {DEFAULT_DB}）")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("scan", help="只读扫描目录并更新档案库")
    p.add_argument("root")
    p.add_argument("--project")
    p.add_argument("--ignore", action="append", help="额外忽略模式，可重复")
    p.add_argument("--volume-uuid")
    p.add_argument("--mount-hint")
    p.set_defaults(func=cmd_scan)

    p = sub.add_parser("scan-config", help="按配置文件扫描多个显式扫描根（含外置卷）")
    p.add_argument("config")
    p.add_argument("--project")
    p.add_argument(
        "--force-cold",
        action="store_true",
        help="手动触发冷目录（外置卷）扫描，默认只在重新挂载时扫描",
    )
    p.set_defaults(func=cmd_scan_config)

    p = sub.add_parser("import", help="导入清单/xlsx/md 目录类文件")
    p.add_argument("root")
    p.add_argument("--project")
    p.set_defaults(func=cmd_import)

    p = sub.add_parser("search", help="全文检索")
    p.add_argument("query")
    p.add_argument("--kind")
    p.add_argument("--status")
    p.add_argument("--project")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_search)

    p = sub.add_parser("show", help="查看卡片详情")
    p.add_argument("card_id", type=int)
    p.add_argument("--json", action="store_true")
    p.add_argument("--provenance", action="store_true")
    p.set_defaults(func=cmd_show)

    p = sub.add_parser("status", help="项目健康状态")
    p.add_argument("--project")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_status)

    p = sub.add_parser("register", help="登记卡片并绑定数字来源")
    p.add_argument("title")
    p.add_argument("--project", required=True)
    p.add_argument("--summary", default="")
    p.add_argument("--kind", default="result")
    p.add_argument("--status", default="unclaimed")
    p.add_argument("--question", default="")
    p.add_argument("--source-ref")
    p.add_argument("--source-path")
    p.add_argument("--thesis-ref")
    p.add_argument(
        "--sources-json",
        help='数字来源 JSON，如 {"0.05":{"path":"a.csv","locator":"row 3"}}',
    )
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_register)

    p = sub.add_parser("link", help="建立卡片/资产关联")
    p.add_argument("--src-type", required=True)
    p.add_argument("--src-id", required=True)
    p.add_argument("--dst-type", required=True)
    p.add_argument("--dst-id", required=True)
    p.add_argument("--rel", required=True)
    p.set_defaults(func=cmd_link)

    p = sub.add_parser("reconcile", help="对账收件箱并可选生成版本族提议")
    p.add_argument("--file", help="追加 JSONL 到收件箱后对账")
    p.add_argument("--propose-families", action="store_true")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_reconcile)

    p = sub.add_parser("export", help="导出人工维护字段与关联（JSON）")
    p.add_argument("--out", help="输出文件，缺省打印到标准输出")
    p.add_argument("--project")
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("bind-numbers", help="稿件数字绑定原型：数值主张与结果表候选来源")
    p.add_argument("--manuscript", required=True, help="稿件文件（md 或 txt）")
    p.add_argument("--tables", required=True, help="结果表目录（csv / xlsx）")
    p.add_argument("--json", action="store_true")
    p.add_argument("--verbose", action="store_true")
    p.set_defaults(func=cmd_bind_numbers)

    p = sub.add_parser("web", help="启动本地网页界面（REST 接口）")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--scan-config", help="扫描根配置文件，用于界面里的增量扫描")
    p.set_defaults(func=cmd_web)
    return parser


def cmd_bind_numbers(args) -> int:
    """稿件数字绑定原型：抽数值主张 → 在结果表里匹配候选来源 → 报覆盖率。"""
    import json as jsonlib

    from provenio.adapters.binding import bind_report

    manuscript = Path(args.manuscript)
    if not manuscript.is_file():
        print(f"找不到稿件文件：{manuscript}")
        return 1
    text = manuscript.read_text(encoding="utf-8", errors="replace")
    report = bind_report(text, args.tables)
    if args.json:
        print(jsonlib.dumps(report, ensure_ascii=False, indent=2))
        return 0
    summary = report["summary"]
    print("稿件数字绑定覆盖率（只读，不写任何文件）")
    print(f"  数值主张 {summary['total']} 条")
    print(f"  有候选来源 {summary['with_candidate']} 条（{summary['candidate_coverage']:.1%}）")
    print(f"  唯一匹配 {summary['unique']} 条（{summary['unique_rate']:.1%}）")
    print(f"  多候选 {summary['ambiguous']} 条")
    print(f"  无来源 {summary['no_source']} 条")
    print(f"  读到结果表 {report['tables']} 张，数值单元格 {report['cells']} 个")
    if args.verbose:
        for match in report["matches"]:
            candidates = "；".join(
                f"{c['table']} {c['locator']}={c['value']}" for c in match["candidates"][:3]
            )
            print(f"  [{match['status']}] {match['value']} → {candidates or '无候选'}")
    return 0


def cmd_web(args) -> int:
    """启动本地网页后端（FastAPI）。"""
    import uvicorn

    from provenio.api.web.app import create_app

    app = create_app(args.db, getattr(args, "scan_config", None))
    print(f"Provenio 本地接口已启动：http://{args.host}:{args.port}/api/health")
    print(f"档案库：{args.db}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())

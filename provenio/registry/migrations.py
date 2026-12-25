"""档案库 SQLite 迁移脚本（M1）。

职责：建立可重建的档案库 `registry.db` 表结构，包含卡片、资产、关联、
版本族、账本引用、来源绑定与两套 FTS5 检索索引（trigram 与二元切分）。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from provenio.registry.assets_index import ensure_assets_index
from provenio.registry.migrations_analysis import (
    MIGRATION_10,
    MIGRATION_10_DOWN,
    MIGRATION_12,
    MIGRATION_12_DOWN,
    MIGRATION_13,
    MIGRATION_13_DOWN,
)
from provenio.registry.migrations_datasets import MIGRATION_9, MIGRATION_9_DOWN
from provenio.registry.migrations_home import MIGRATION_21, MIGRATION_21_DOWN
from provenio.registry.migrations_hub import (
    MIGRATION_17,
    MIGRATION_17_DOWN,
    MIGRATION_18,
    MIGRATION_18_DOWN,
    MIGRATION_19,
    MIGRATION_19_DOWN,
    MIGRATION_20,
    MIGRATION_20_DOWN,
)
from provenio.registry.migrations_library import (
    MIGRATION_3,
    MIGRATION_3_DOWN,
    MIGRATION_4,
    MIGRATION_4_DOWN,
    MIGRATION_5,
    MIGRATION_5_DOWN,
    MIGRATION_6,
    MIGRATION_6_DOWN,
    MIGRATION_7,
    MIGRATION_7_DOWN,
)
from provenio.registry.migrations_numbers import MIGRATION_8, MIGRATION_8_DOWN
from provenio.registry.migrations_r1 import MIGRATION_16, MIGRATION_16_DOWN
from provenio.registry.migrations_reports import MIGRATION_11, MIGRATION_11_DOWN
from provenio.registry.migrations_s3 import (
    MIGRATION_14,
    MIGRATION_14_DOWN,
    MIGRATION_15,
    MIGRATION_15_DOWN,
)

MIGRATION_1 = """
-- 项目与扫描根
CREATE TABLE IF NOT EXISTS projects (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    root_path TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scan_roots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL,
    ignore_globs TEXT NOT NULL DEFAULT '[]',
    last_scan_at TEXT,
    volume_uuid TEXT,
    mount_hint TEXT,
    online INTEGER NOT NULL DEFAULT 1,
    UNIQUE(project_id, path)
);

CREATE TABLE IF NOT EXISTS root_remaps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    old_root TEXT NOT NULL,
    new_root TEXT NOT NULL,
    confirmed_at TEXT NOT NULL
);

-- 磁盘上的真实文件（可重建）
CREATE TABLE IF NOT EXISTS assets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path TEXT NOT NULL UNIQUE,
    rel_path TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other'
        CHECK (kind IN ('script', 'table', 'figure', 'doc', 'report', 'raw', 'other')),
    size INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT,
    sha256 TEXT,
    first_seen TEXT NOT NULL,
    last_seen TEXT NOT NULL,
    exists_flag INTEGER NOT NULL DEFAULT 1,
    family_id INTEGER REFERENCES families(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS idx_assets_project_exists ON assets(project_id, exists_flag);
CREATE INDEX IF NOT EXISTS idx_assets_rel_path ON assets(rel_path);

-- 卡片：以结论/图/表/脚本/报告为单位的人可读记录（含人工字段）
CREATE TABLE IF NOT EXISTS cards (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'result'
        CHECK (kind IN (
            'result', 'figure', 'table', 'claim', 'script',
            'dataset', 'report', 'handoff', 'decision'
        )),
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL DEFAULT '',
    question TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'draft'
        CHECK (status IN ('draft', 'final', 'superseded', 'exploratory', 'preset', 'unclaimed')),
    thesis_ref TEXT,
    created_by TEXT NOT NULL DEFAULT 'human',
    source_ref TEXT,
    source_path TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    confirmed_by_user INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_cards_project_status ON cards(project_id, status);
CREATE INDEX IF NOT EXISTS idx_cards_source_path ON cards(source_path);

-- 关联
CREATE TABLE IF NOT EXISTS links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    src_type TEXT NOT NULL,
    src_id TEXT NOT NULL,
    dst_type TEXT NOT NULL,
    dst_id TEXT NOT NULL,
    rel TEXT NOT NULL
        CHECK (rel IN ('derived_from', 'uses', 'cites', 'supersedes', 'binds_to', 'verified_by')),
    created_at TEXT NOT NULL,
    UNIQUE(src_type, src_id, dst_type, dst_id, rel)
);

CREATE TABLE IF NOT EXISTS card_assets (
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    asset_id INTEGER NOT NULL REFERENCES assets(id) ON DELETE CASCADE,
    role TEXT NOT NULL DEFAULT 'output'
        CHECK (role IN ('output', 'input', 'script', 'report')),
    PRIMARY KEY (card_id, asset_id, role)
);

-- 版本族（自动提议，需用户确认）
CREATE TABLE IF NOT EXISTS families (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    rule TEXT NOT NULL DEFAULT '',
    confirmed_by_user INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS family_proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    rule TEXT NOT NULL DEFAULT '',
    members_json TEXT NOT NULL,
    successor TEXT,
    created_at TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'proposed'
        CHECK (state IN ('proposed', 'confirmed', 'rejected'))
);

-- 账本引用
CREATE TABLE IF NOT EXISTS ledger_refs (
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    ledger_file TEXT NOT NULL,
    event_hash TEXT NOT NULL,
    PRIMARY KEY (card_id, ledger_file, event_hash)
);

-- 收件箱（智能体登记，随后对账）
CREATE TABLE IF NOT EXISTS inbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    agent TEXT,
    payload_json TEXT NOT NULL,
    state TEXT NOT NULL DEFAULT 'pending'
        CHECK (state IN ('pending', 'accepted', 'rejected'))
);

-- 来源绑定：卡片摘要中的每个数字携带来源指针与核验状态
CREATE TABLE IF NOT EXISTS card_numbers (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER NOT NULL REFERENCES cards(id) ON DELETE CASCADE,
    value_text TEXT NOT NULL,
    start_pos INTEGER NOT NULL DEFAULT 0,
    end_pos INTEGER NOT NULL DEFAULT 0,
    source_pointer TEXT,
    verified INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_card_numbers_card ON card_numbers(card_id);

-- 检索：trigram（>=3 字）与二元切分（1-2 字查询）
CREATE VIRTUAL TABLE IF NOT EXISTS docs_fts USING fts5(
    title,
    summary,
    body_trigram,
    tokenize = 'trigram'
);

CREATE VIRTUAL TABLE IF NOT EXISTS docs_bigram USING fts5(
    title,
    summary,
    body_bigram,
    tokenize = 'unicode61'
);
"""

MIGRATION_2 = """
-- T1.9 临时只读界面（Datasette）预置视图
DROP VIEW IF EXISTS v_recent_changes;
CREATE VIEW v_recent_changes AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title, c.status,
       c.created_by, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
ORDER BY c.updated_at DESC, c.id DESC;

DROP VIEW IF EXISTS v_unclaimed_cards;
CREATE VIEW v_unclaimed_cards AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title,
       c.status, c.created_by, c.source_ref, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
WHERE c.confirmed_by_user = 0 OR c.status = 'unclaimed'
ORDER BY c.updated_at DESC, c.id DESC;

DROP VIEW IF EXISTS v_version_families;
CREATE VIEW v_version_families AS
SELECT fp.id AS proposal_id, fp.name AS family, fp.state, fp.successor,
       fp.rule, CAST(je.key AS INTEGER) + 1 AS member_order,
       je.value AS member
FROM family_proposals fp, json_each(fp.members_json) AS je
ORDER BY fp.id, member_order;
"""

MIGRATION_22 = "ALTER TABLE qa_logs ADD COLUMN profile_hash TEXT NOT NULL DEFAULT '';"
MIGRATION_22_DOWN = "ALTER TABLE qa_logs DROP COLUMN profile_hash;"

MIGRATIONS: list[tuple[int, str]] = [
    (1, MIGRATION_1),
    (2, MIGRATION_2),
    (3, MIGRATION_3),
    (4, MIGRATION_4),
    (5, MIGRATION_5),
    (6, MIGRATION_6),
    (7, MIGRATION_7),
    (8, MIGRATION_8),
    (9, MIGRATION_9),
    (10, MIGRATION_10),
    (11, MIGRATION_11),
    (12, MIGRATION_12),
    (13, MIGRATION_13),
    (14, MIGRATION_14),
    (15, MIGRATION_15),
    (16, MIGRATION_16),
    (17, MIGRATION_17),
    (18, MIGRATION_18),
    (19, MIGRATION_19),
    (20, MIGRATION_20),
    (21, MIGRATION_21),
    (22, MIGRATION_22),
]
MIGRATIONS_DOWN: dict[int, str] = {
    3: MIGRATION_3_DOWN,
    4: MIGRATION_4_DOWN,
    5: MIGRATION_5_DOWN,
    6: MIGRATION_6_DOWN,
    7: MIGRATION_7_DOWN,
    8: MIGRATION_8_DOWN,
    9: MIGRATION_9_DOWN,
    10: MIGRATION_10_DOWN,
    11: MIGRATION_11_DOWN,
    12: MIGRATION_12_DOWN,
    13: MIGRATION_13_DOWN,
    14: MIGRATION_14_DOWN,
    15: MIGRATION_15_DOWN,
    16: MIGRATION_16_DOWN,
    17: MIGRATION_17_DOWN,
    18: MIGRATION_18_DOWN,
    19: MIGRATION_19_DOWN,
    20: MIGRATION_20_DOWN,
    21: MIGRATION_21_DOWN,
    22: MIGRATION_22_DOWN,
}

LITERATURE_TABLES = ("paper", "passage", "note", "claim", "claim_support")


class MigrationRefused(RuntimeError):
    """降级被拒绝：目标版本无法无损容纳现有数据。"""


def _run_script(conn: sqlite3.Connection, sql: str) -> None:
    try:
        conn.executescript(sql)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        conn.execute("PRAGMA foreign_keys = ON")
        raise
    conn.execute("PRAGMA foreign_keys = ON")


def connect(path: str | Path) -> sqlite3.Connection:
    """打开档案库连接，启用外键与 WAL 之外的安全参数。"""
    if isinstance(path, sqlite3.Connection):
        raise TypeError("connect() 需要数据库文件路径，不能传入已有的 sqlite3.Connection")
    if not isinstance(path, (str, Path)):
        raise TypeError(f"数据库路径必须是 str 或 Path，收到 {type(path).__name__}")
    if isinstance(path, str) and (path.startswith("<sqlite3.Connection") or not path.strip()):
        raise ValueError(f"非法数据库路径：{path!r}")
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn: sqlite3.Connection) -> list[int]:
    """按顺序应用尚未执行的迁移，返回本次应用的版本号列表。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = {row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()}
    applied_now: list[int] = []
    for version, sql in MIGRATIONS:
        if version in applied:
            continue
        _run_script(conn, sql)
        conn.execute(
            "INSERT INTO schema_migrations(version, applied_at) VALUES (?, datetime('now'))",
            (version,),
        )
        conn.commit()
        applied_now.append(version)
    return applied_now


def downgrade(conn: sqlite3.Connection, target_version: int) -> list[int]:
    """按版本号从高到低降级到 target_version，返回本次降级的版本号列表。"""
    if target_version < 0:
        raise ValueError("target_version 不能为负")
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        "version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    applied = sorted(
        row[0] for row in conn.execute("SELECT version FROM schema_migrations").fetchall()
    )
    if 3 in applied and target_version < 3:
        _assert_literature_empty(conn)
    downgraded: list[int] = []
    for version in reversed(applied):
        if version <= target_version:
            break
        sql = MIGRATIONS_DOWN.get(version)
        if sql is None:
            raise ValueError(f"版本 {version} 没有降级脚本")
        if version == 3:
            _assert_literature_empty(conn)
        _run_script(conn, sql)
        conn.execute("DELETE FROM schema_migrations WHERE version=?", (version,))
        conn.commit()
        downgraded.append(version)
    return downgraded


def _assert_literature_empty(conn: sqlite3.Connection) -> None:
    rows = 0
    for table in LITERATURE_TABLES:
        rows += int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
    lit_cards = int(
        conn.execute("SELECT COUNT(*) FROM cards WHERE kind IN ('paper', 'note')").fetchone()[0]
    )
    if rows or lit_cards:
        raise MigrationRefused("文献库或文献卡片非空，拒绝降级 v3→v2")


def init_db(path: str | Path) -> sqlite3.Connection:
    """创建（或打开）档案库并迁移到最新版本。"""
    conn = connect(path)
    migrate(conn)
    ensure_assets_index(conn)
    return conn

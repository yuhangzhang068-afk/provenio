"""PF1 数字绑定与一致性监视的表结构（迁移 8）。

manuscripts 稿件；manuscript_claims 稿件里的数值主张；claim_candidates 候选来源
单元格；claim_files 人工确认时登记的文件指纹（来源表、脚本、输入数据）；
binding_events 只追加的确认账本（确认、解除、过期、核对）。
"""

from __future__ import annotations

MIGRATION_8 = """
CREATE TABLE IF NOT EXISTS manuscripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER REFERENCES projects(id),
    title TEXT NOT NULL,
    path TEXT NOT NULL UNIQUE,
    format TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    tables_dir TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS manuscript_claims (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manuscript_id INTEGER NOT NULL REFERENCES manuscripts(id) ON DELETE CASCADE,
    ordinal INTEGER NOT NULL,
    line INTEGER NOT NULL DEFAULT 1,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    value_text TEXT NOT NULL,
    number REAL NOT NULL,
    unit TEXT,
    kind TEXT NOT NULL DEFAULT 'number',
    context TEXT NOT NULL DEFAULT '',
    match_status TEXT NOT NULL DEFAULT 'no_source'
        CHECK (match_status IN ('unique', 'ambiguous', 'no_source')),
    candidate_total INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'unbound'
        CHECK (status IN ('unbound', 'confirmed', 'stale')),
    source_path TEXT,
    source_sheet TEXT,
    source_cell TEXT,
    source_value TEXT,
    script_path TEXT,
    input_paths_json TEXT NOT NULL DEFAULT '[]',
    confirmed_at TEXT,
    stale_reason TEXT,
    crosscheck_verdict TEXT,
    crosscheck_detail TEXT,
    crosscheck_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_manuscript_claims_manuscript
    ON manuscript_claims(manuscript_id, ordinal);

CREATE TABLE IF NOT EXISTS claim_candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    claim_id INTEGER NOT NULL REFERENCES manuscript_claims(id) ON DELETE CASCADE,
    table_path TEXT NOT NULL,
    sheet TEXT,
    cell TEXT NOT NULL,
    value_text TEXT NOT NULL,
    value_number REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_claim_candidates_claim ON claim_candidates(claim_id);

CREATE TABLE IF NOT EXISTS claim_files (
    claim_id INTEGER NOT NULL REFERENCES manuscript_claims(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('table', 'script', 'input')),
    path TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    PRIMARY KEY (claim_id, role, path)
);

CREATE TABLE IF NOT EXISTS binding_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts TEXT NOT NULL,
    manuscript_id INTEGER,
    claim_id INTEGER,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_binding_events_claim ON binding_events(claim_id, id);
CREATE INDEX IF NOT EXISTS idx_binding_events_manuscript ON binding_events(manuscript_id, id);
"""

MIGRATION_8_DOWN = """
DROP TABLE IF EXISTS binding_events;
DROP TABLE IF EXISTS claim_files;
DROP TABLE IF EXISTS claim_candidates;
DROP TABLE IF EXISTS manuscript_claims;
DROP TABLE IF EXISTS manuscripts;
"""

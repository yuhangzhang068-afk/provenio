"""个人研究数据台账（hub）表结构：扫描快照、文件、问题发现、图-数据-章节对照。"""

from __future__ import annotations

MIGRATION_17 = """
CREATE TABLE IF NOT EXISTS hub_scans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    root_path TEXT NOT NULL,
    started_at TEXT NOT NULL,
    finished_at TEXT NOT NULL,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    files_total INTEGER NOT NULL DEFAULT 0,
    total_bytes INTEGER NOT NULL DEFAULT 0,
    hashed INTEGER NOT NULL DEFAULT 0,
    skipped_large INTEGER NOT NULL DEFAULT 0,
    skipped_other INTEGER NOT NULL DEFAULT 0,
    skipped_dirs INTEGER NOT NULL DEFAULT 0,
    skipped_symlinks INTEGER NOT NULL DEFAULT 0,
    hash_limit_bytes INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS hub_files (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES hub_scans(id) ON DELETE CASCADE,
    rel_path TEXT NOT NULL,
    abs_path TEXT NOT NULL,
    name TEXT NOT NULL,
    category TEXT NOT NULL,
    ext TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    mtime REAL NOT NULL DEFAULT 0,
    sha256 TEXT,
    hash_status TEXT NOT NULL DEFAULT 'pending',
    task_no TEXT NOT NULL DEFAULT '',
    file_date TEXT NOT NULL DEFAULT '',
    parent_dir TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_hub_files_scan ON hub_files(scan_id, category, parent_dir);
CREATE INDEX IF NOT EXISTS idx_hub_files_sha ON hub_files(scan_id, sha256);
CREATE INDEX IF NOT EXISTS idx_hub_files_task ON hub_files(scan_id, task_no);

CREATE TABLE IF NOT EXISTS hub_findings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES hub_scans(id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    severity TEXT NOT NULL DEFAULT 'low',
    task_no TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    file_ids_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hub_findings_scan ON hub_findings(scan_id, kind, severity);

CREATE TABLE IF NOT EXISTS hub_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scan_id INTEGER NOT NULL REFERENCES hub_scans(id) ON DELETE CASCADE,
    figure_file_id INTEGER NOT NULL REFERENCES hub_files(id) ON DELETE CASCADE,
    data_file_id INTEGER REFERENCES hub_files(id) ON DELETE SET NULL,
    script_file_id INTEGER REFERENCES hub_files(id) ON DELETE SET NULL,
    manuscript_file_id INTEGER REFERENCES hub_files(id) ON DELETE SET NULL,
    chapter TEXT NOT NULL DEFAULT '待确认',
    confidence REAL NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'pending',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_hub_links_scan ON hub_links(scan_id, status);
"""

MIGRATION_17_DOWN = """
DROP TABLE IF EXISTS hub_links;
DROP TABLE IF EXISTS hub_findings;
DROP TABLE IF EXISTS hub_files;
DROP TABLE IF EXISTS hub_scans;
"""

MIGRATION_18 = """
ALTER TABLE hub_findings ADD COLUMN verified INTEGER NOT NULL DEFAULT 0;
"""

MIGRATION_18_DOWN = """
ALTER TABLE hub_findings DROP COLUMN verified;
"""

MIGRATION_19 = """
CREATE TABLE IF NOT EXISTS knowledge_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'note',
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    tags TEXT NOT NULL DEFAULT '',
    source_path TEXT NOT NULL DEFAULT '',
    source_file_id INTEGER,
    location TEXT NOT NULL DEFAULT '',
    embedding BLOB,
    embedding_dim INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_kind ON knowledge_entries(kind);
CREATE TABLE IF NOT EXISTS knowledge_links (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entry_id INTEGER NOT NULL REFERENCES knowledge_entries(id) ON DELETE CASCADE,
    target_type TEXT NOT NULL,
    target_id INTEGER NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_knowledge_links_target ON knowledge_links(target_type, target_id);
CREATE TABLE IF NOT EXISTS qa_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    question TEXT NOT NULL,
    mode TEXT NOT NULL DEFAULT 'retrieve',
    answer TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    refused INTEGER NOT NULL DEFAULT 0,
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
"""

MIGRATION_19_DOWN = """
DROP TABLE IF EXISTS qa_logs;
DROP TABLE IF EXISTS knowledge_links;
DROP TABLE IF EXISTS knowledge_entries;
"""

MIGRATION_20 = """
ALTER TABLE knowledge_entries ADD COLUMN embedding_model TEXT NOT NULL DEFAULT '';
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(
    title, body, tags, content='knowledge_entries', content_rowid='id', tokenize='trigram'
);
INSERT INTO knowledge_fts(rowid, title, body, tags)
SELECT id, title, body, tags FROM knowledge_entries;
CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(rowid, title, body, tags)
    VALUES (new.id, new.title, new.body, new.tags);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body, tags)
    VALUES ('delete', old.id, old.title, old.body, old.tags);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge_entries BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body, tags)
    VALUES ('delete', old.id, old.title, old.body, old.tags);
    INSERT INTO knowledge_fts(rowid, title, body, tags)
    VALUES (new.id, new.title, new.body, new.tags);
END;
CREATE TABLE IF NOT EXISTS ai_usage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    channel TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    input_chars INTEGER NOT NULL DEFAULT 0,
    output_chars INTEGER NOT NULL DEFAULT 0,
    tokens_in INTEGER NOT NULL DEFAULT 0,
    tokens_out INTEGER NOT NULL DEFAULT 0,
    cost_usd REAL NOT NULL DEFAULT 0,
    fallback TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_usage_channel_time ON ai_usage(channel, created_at);
CREATE TABLE IF NOT EXISTS ai_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""

MIGRATION_20_DOWN = """
DROP TABLE IF EXISTS ai_settings;
DROP TABLE IF EXISTS ai_usage;
DROP TRIGGER IF EXISTS knowledge_au;
DROP TRIGGER IF EXISTS knowledge_ad;
DROP TRIGGER IF EXISTS knowledge_ai;
DROP TABLE IF EXISTS knowledge_fts;
ALTER TABLE knowledge_entries DROP COLUMN embedding_model;
"""

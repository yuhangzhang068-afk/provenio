"""文献库数据库迁移 SQL（v3，合成测试与生产共用）。"""

from __future__ import annotations

MIGRATION_3 = """
-- 文献库：paper/passage/note/claim/claim_support，paper 与 note 同时是卡片
PRAGMA foreign_keys=OFF;
BEGIN;
DROP VIEW IF EXISTS v_recent_changes;
DROP VIEW IF EXISTS v_unclaimed_cards;

CREATE TABLE cards_v3 (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'result'
        CHECK (kind IN (
            'result', 'figure', 'table', 'claim', 'script',
            'dataset', 'report', 'handoff', 'decision', 'paper', 'note'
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
INSERT INTO cards_v3
SELECT id, project_id, kind, title, summary, body, question, status, thesis_ref,
       created_by, source_ref, source_path, created_at, updated_at, confirmed_by_user, extra_json
FROM cards;
DROP TABLE cards;
ALTER TABLE cards_v3 RENAME TO cards;
CREATE INDEX IF NOT EXISTS idx_cards_project_status ON cards(project_id, status);
CREATE INDEX IF NOT EXISTS idx_cards_source_path ON cards(source_path);

CREATE VIEW v_recent_changes AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title, c.status,
       c.created_by, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
ORDER BY c.updated_at DESC, c.id DESC;

CREATE VIEW v_unclaimed_cards AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title,
       c.status, c.created_by, c.source_ref, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
WHERE c.confirmed_by_user = 0 OR c.status = 'unclaimed'
ORDER BY c.updated_at DESC, c.id DESC;

CREATE TABLE IF NOT EXISTS paper (
    card_id INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    doi TEXT,
    pmid TEXT,
    title TEXT NOT NULL DEFAULT '',
    authors TEXT NOT NULL DEFAULT '[]',
    year INTEGER,
    venue TEXT NOT NULL DEFAULT '',
    pdf_path TEXT,
    pdf_sha256 TEXT,
    corpus TEXT NOT NULL DEFAULT 'public'
        CHECK (corpus IN ('public', 'private')),
    meta_source TEXT NOT NULL DEFAULT '',
    meta_fetched_at TEXT,
    source_status_json TEXT NOT NULL DEFAULT '{}',
    notice_status TEXT NOT NULL DEFAULT 'unchecked'
        CHECK (notice_status IN ('none_found', 'retracted', 'corrected', 'concern', 'unchecked')),
    notice_checked_at TEXT,
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS uq_paper_doi_corpus ON paper(doi, corpus)
    WHERE doi IS NOT NULL AND doi <> '';
CREATE INDEX IF NOT EXISTS idx_paper_sha256 ON paper(pdf_sha256);
CREATE INDEX IF NOT EXISTS idx_paper_notice ON paper(notice_status, notice_checked_at);

CREATE TABLE IF NOT EXISTS passage (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    paper_id INTEGER NOT NULL REFERENCES paper(card_id) ON DELETE CASCADE,
    section TEXT NOT NULL DEFAULT '',
    page INTEGER,
    char_start INTEGER NOT NULL DEFAULT 0,
    char_end INTEGER NOT NULL DEFAULT 0,
    text TEXT NOT NULL,
    text_sha256 TEXT NOT NULL,
    embedding BLOB
);
CREATE INDEX IF NOT EXISTS idx_passage_paper ON passage(paper_id, page, char_start);

CREATE TABLE IF NOT EXISTS note (
    card_id INTEGER PRIMARY KEY REFERENCES cards(id) ON DELETE CASCADE,
    paper_id INTEGER NOT NULL REFERENCES paper(card_id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'summary'
        CHECK (kind IN ('summary', 'method', 'result', 'quote')),
    body TEXT NOT NULL DEFAULT '',
    created_by TEXT NOT NULL DEFAULT 'human'
);
CREATE INDEX IF NOT EXISTS idx_note_paper ON note(paper_id);

CREATE TABLE IF NOT EXISTS claim (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    card_id INTEGER REFERENCES cards(id) ON DELETE SET NULL,
    text TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT 'ledger'
        CHECK (scope IN ('thesis', 'ledger', 'note')),
    status TEXT NOT NULL DEFAULT 'unchecked'
        CHECK (status IN ('supported', 'partial', 'unsupported', 'unchecked'))
);
CREATE INDEX IF NOT EXISTS idx_claim_card ON claim(card_id);
CREATE INDEX IF NOT EXISTS idx_claim_status ON claim(status);

CREATE TABLE IF NOT EXISTS claim_support (
    claim_id INTEGER NOT NULL REFERENCES claim(id) ON DELETE CASCADE,
    passage_id INTEGER NOT NULL REFERENCES passage(id) ON DELETE CASCADE,
    verdict TEXT NOT NULL
        CHECK (verdict IN ('supported', 'partial', 'unsupported', 'not_found')),
    verified_by TEXT NOT NULL,
    verified_at TEXT NOT NULL,
    PRIMARY KEY (claim_id, passage_id, verified_by)
);
CREATE INDEX IF NOT EXISTS idx_claim_support_claim ON claim_support(claim_id);

DROP VIEW IF EXISTS v_library_papers;
CREATE VIEW v_library_papers AS
SELECT p.card_id, c.title, p.doi, p.year, p.venue, p.corpus, p.notice_status,
       p.notice_checked_at, p.meta_fetched_at
FROM paper p JOIN cards c ON c.id = p.card_id;

DROP VIEW IF EXISTS v_library_claims;
CREATE VIEW v_library_claims AS
SELECT cl.id AS claim_id, cl.text, cl.scope, cl.status,
       cs.passage_id, cs.verdict, cs.verified_by, cs.verified_at,
       pa.paper_id, pa.page, pa.char_start, pa.char_end
FROM claim cl
LEFT JOIN claim_support cs ON cs.claim_id = cl.id
LEFT JOIN passage pa ON pa.id = cs.passage_id;

COMMIT;
PRAGMA foreign_keys=ON;
"""

MIGRATION_3_DOWN = """
PRAGMA foreign_keys=OFF;
BEGIN;
DROP VIEW IF EXISTS v_library_claims;
DROP VIEW IF EXISTS v_library_papers;
DROP VIEW IF EXISTS v_recent_changes;
DROP VIEW IF EXISTS v_unclaimed_cards;
DROP TABLE IF EXISTS claim_support;
DROP TABLE IF EXISTS claim;
DROP TABLE IF EXISTS note;
DROP TABLE IF EXISTS passage;
DROP TABLE IF EXISTS paper;

CREATE TABLE cards_v2 (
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
INSERT INTO cards_v2
SELECT id, project_id, kind, title, summary, body, question, status, thesis_ref,
       created_by, source_ref, source_path, created_at, updated_at, confirmed_by_user, extra_json
FROM cards;
DROP TABLE cards;
ALTER TABLE cards_v2 RENAME TO cards;
CREATE INDEX IF NOT EXISTS idx_cards_project_status ON cards(project_id, status);
CREATE INDEX IF NOT EXISTS idx_cards_source_path ON cards(source_path);

CREATE VIEW v_recent_changes AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title, c.status,
       c.created_by, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
ORDER BY c.updated_at DESC, c.id DESC;

CREATE VIEW v_unclaimed_cards AS
SELECT c.id AS card_id, c.project_id, p.name AS project, c.kind, c.title,
       c.status, c.created_by, c.source_ref, c.source_path, c.updated_at
FROM cards c LEFT JOIN projects p ON p.id = c.project_id
WHERE c.confirmed_by_user = 0 OR c.status = 'unclaimed'
ORDER BY c.updated_at DESC, c.id DESC;
COMMIT;
PRAGMA foreign_keys=ON;
"""

MIGRATION_4 = """
-- L2：段落全文检索（trigram）与阅读清单视图
CREATE VIRTUAL TABLE IF NOT EXISTS passage_fts USING fts5(
    text,
    tokenize = 'trigram'
);

DROP TRIGGER IF EXISTS trg_passage_ai;
CREATE TRIGGER trg_passage_ai AFTER INSERT ON passage BEGIN
    INSERT INTO passage_fts(rowid, text) VALUES (new.id, new.text);
END;
DROP TRIGGER IF EXISTS trg_passage_ad;
CREATE TRIGGER trg_passage_ad AFTER DELETE ON passage BEGIN
    DELETE FROM passage_fts WHERE rowid = old.id;
END;
DROP TRIGGER IF EXISTS trg_passage_au;
CREATE TRIGGER trg_passage_au AFTER UPDATE OF text ON passage BEGIN
    DELETE FROM passage_fts WHERE rowid = old.id;
    INSERT INTO passage_fts(rowid, text) VALUES (new.id, new.text);
END;

INSERT INTO passage_fts(rowid, text)
SELECT id, text FROM passage
WHERE id NOT IN (SELECT rowid FROM passage_fts);

DROP VIEW IF EXISTS v_library_reading_list;
CREATE VIEW v_library_reading_list AS
SELECT
    p.card_id,
    c.title,
    COALESCE(json_extract(p.extra_json, '$.reading.priority'), '未分级') AS priority,
    COALESCE(json_extract(p.extra_json, '$.reading.topic'), '未分类') AS topic,
    CASE
        WHEN json_valid(p.authors) AND json_array_length(p.authors) > 0 THEN
            json_extract(p.authors, '$[0]') ||
            CASE WHEN json_array_length(p.authors) > 1 THEN ' 等' ELSE '' END ||
            CASE WHEN p.year IS NOT NULL THEN ' (' || p.year || ')' ELSE '' END
        WHEN p.year IS NOT NULL THEN '(' || p.year || ')'
        ELSE ''
    END AS author_year,
    p.venue,
    p.doi,
    p.corpus,
    p.notice_status,
    p.notice_checked_at,
    CASE p.notice_status
        WHEN 'none_found' THEN
            '未检出通知（检索时间：' || COALESCE(p.notice_checked_at, '未知') || '）'
        WHEN 'retracted' THEN '已检出撤稿通知'
        WHEN 'corrected' THEN '已检出更正通知'
        WHEN 'concern' THEN '已检出关注声明'
        ELSE '未核验（尚未成功查询）'
    END AS notice_text,
    p.meta_source,
    p.pdf_path
FROM paper p JOIN cards c ON c.id = p.card_id
ORDER BY p.card_id;
"""

MIGRATION_4_DOWN = """
DROP VIEW IF EXISTS v_library_reading_list;
DROP TRIGGER IF EXISTS trg_passage_au;
DROP TRIGGER IF EXISTS trg_passage_ad;
DROP TRIGGER IF EXISTS trg_passage_ai;
DROP TABLE IF EXISTS passage_fts;
"""

MIGRATION_5 = """
-- L2 扫描：外置卷显式扫描根与离线资产视图
DROP VIEW IF EXISTS v_offline_assets;
CREATE VIEW v_offline_assets AS
SELECT a.id AS asset_id, a.project_id, a.rel_path, a.kind, a.size, a.mtime,
       a.exists_flag, sr.id AS scan_root_id, sr.path AS scan_root_path,
       sr.volume_uuid, sr.mount_hint, '离线' AS state
FROM assets a
JOIN scan_roots sr
  ON sr.project_id = a.project_id
 AND (a.path = sr.path OR a.path LIKE sr.path || '/%' ESCAPE '\\')
WHERE sr.online = 0;
"""

MIGRATION_5_DOWN = """
DROP VIEW IF EXISTS v_offline_assets;
"""

MIGRATION_6 = """
-- 扫描：记录卷的设备标识，用于检测外置卷是否重新挂载
ALTER TABLE scan_roots ADD COLUMN device_id TEXT;
"""

MIGRATION_6_DOWN = """
ALTER TABLE scan_roots DROP COLUMN device_id;
"""

MIGRATION_7 = """
-- B 类：资产文件名与相对路径进入检索
ALTER TABLE assets ADD COLUMN name TEXT;
ALTER TABLE assets ADD COLUMN bigram_text TEXT;

CREATE VIRTUAL TABLE IF NOT EXISTS assets_fts USING fts5(
    name,
    rel_path,
    tokenize = 'trigram'
);

CREATE VIRTUAL TABLE IF NOT EXISTS assets_bigram USING fts5(
    bigram_text,
    tokenize = 'unicode61'
);
"""

MIGRATION_7_DOWN = """
DROP TABLE IF EXISTS assets_bigram;
DROP TABLE IF EXISTS assets_fts;
ALTER TABLE assets DROP COLUMN bigram_text;
ALTER TABLE assets DROP COLUMN name;
"""

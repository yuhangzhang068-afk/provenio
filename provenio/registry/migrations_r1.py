"""S5 迁移（16）：数据登记簿来源/许可/存放类型、决策账本、文献引用核验记录。"""

MIGRATION_16 = """
ALTER TABLE datasets ADD COLUMN source TEXT NOT NULL DEFAULT '';
ALTER TABLE datasets ADD COLUMN license TEXT NOT NULL DEFAULT '';
ALTER TABLE datasets ADD COLUMN storage_kind TEXT NOT NULL DEFAULT 'local';

CREATE TABLE IF NOT EXISTS decision_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL DEFAULT 0,
    dataset_id INTEGER NOT NULL DEFAULT 0,
    kind TEXT NOT NULL DEFAULT 'analysis',
    summary TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    params_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_decision_ledger_run ON decision_ledger(run_id);
CREATE INDEX IF NOT EXISTS idx_decision_ledger_dataset ON decision_ledger(dataset_id);

CREATE TABLE IF NOT EXISTS citation_checks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    manuscript_id INTEGER,
    claim_id INTEGER,
    card_id INTEGER,
    citation_text TEXT NOT NULL,
    identifier TEXT NOT NULL DEFAULT '',
    query TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'unavailable',
    verdict TEXT NOT NULL DEFAULT '',
    evidence_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_citation_checks_manuscript ON citation_checks(manuscript_id);
"""

MIGRATION_16_DOWN = """
DROP INDEX IF EXISTS idx_citation_checks_manuscript;
DROP TABLE IF EXISTS citation_checks;
DROP INDEX IF EXISTS idx_decision_ledger_dataset;
DROP INDEX IF EXISTS idx_decision_ledger_run;
DROP TABLE IF EXISTS decision_ledger;
ALTER TABLE datasets DROP COLUMN storage_kind;
ALTER TABLE datasets DROP COLUMN license;
ALTER TABLE datasets DROP COLUMN source;
"""

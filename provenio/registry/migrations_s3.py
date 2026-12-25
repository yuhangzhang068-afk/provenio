"""S3 迁移（W13）：图件返修历史表 figure_revisions。"""

MIGRATION_14 = """
CREATE TABLE IF NOT EXISTS figure_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    figure_id INTEGER NOT NULL REFERENCES figures(id) ON DELETE CASCADE,
    instruction TEXT NOT NULL,
    selection_json TEXT NOT NULL DEFAULT '',
    changes_json TEXT NOT NULL DEFAULT '{}',
    spec_before_json TEXT NOT NULL DEFAULT '{}',
    spec_after_json TEXT NOT NULL DEFAULT '{}',
    title_before TEXT NOT NULL DEFAULT '',
    title_after TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_figure_revisions_figure ON figure_revisions(figure_id);
"""

MIGRATION_14_DOWN = """
DROP INDEX IF EXISTS idx_figure_revisions_figure;
DROP TABLE IF EXISTS figure_revisions;
"""


MIGRATION_15 = """
CREATE TABLE IF NOT EXISTS execution_environments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL CHECK (kind IN ('local', 'remote')),
    name TEXT NOT NULL,
    host TEXT NOT NULL DEFAULT '',
    port INTEGER NOT NULL DEFAULT 22,
    username TEXT NOT NULL DEFAULT '',
    credential_env TEXT NOT NULL DEFAULT '',
    remote_dir TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);
INSERT INTO execution_environments(
    kind, name, host, port, username, credential_env, remote_dir, enabled, created_at
)
VALUES ('local', '本机（默认）', '', 0, '', '', '', 1, datetime('now'));
"""

MIGRATION_15_DOWN = """
DROP TABLE IF EXISTS execution_environments;
"""

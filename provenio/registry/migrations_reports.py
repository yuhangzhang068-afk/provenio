"""迁移 11：报告、分享设置与站点批注（PW-W4）。"""

from __future__ import annotations

MIGRATION_11 = """
CREATE TABLE IF NOT EXISTS reports (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    dataset_id INTEGER,
    run_ids_json TEXT NOT NULL DEFAULT '[]',
    share_json TEXT NOT NULL DEFAULT '{}',
    content_md TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS report_annotations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    report_id INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
    anchor TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    author TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
"""

MIGRATION_11_DOWN = """
DROP TABLE IF EXISTS report_annotations;
DROP TABLE IF EXISTS reports;
"""

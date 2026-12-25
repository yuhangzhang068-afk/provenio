"""科研之家：入库清单（只存路径与元数据，原文件不动）。"""

MIGRATION_21 = """
CREATE TABLE IF NOT EXISTS home_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch INTEGER NOT NULL,
    path TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    ftype TEXT NOT NULL CHECK (ftype IN ('table', 'image', 'pdf', 'word')),
    project TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    mtime_ns INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'indexed', 'failed')),
    error TEXT NOT NULL DEFAULT '',
    added_at TEXT NOT NULL
);
"""

MIGRATION_21_DOWN = """
DROP TABLE IF EXISTS home_items;
"""

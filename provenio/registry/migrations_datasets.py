"""PW-W1 数据工作台的表结构（迁移 9）。

datasets 数据集元数据（名称、说明、批次、采集日期、存放位置、离线标记）；
dataset_versions 每次上传或编辑生成一个版本，记录文件名、实际存放路径、
格式、sha256、行列数、画像 JSON 与来源（upload / edit）。
"""

from __future__ import annotations

MIGRATION_9 = """
CREATE TABLE IF NOT EXISTS datasets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    batch TEXT NOT NULL DEFAULT '',
    collected_at TEXT NOT NULL DEFAULT '',
    storage_location TEXT NOT NULL DEFAULT '',
    is_offline INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dataset_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL REFERENCES datasets(id) ON DELETE CASCADE,
    version_no INTEGER NOT NULL,
    filename TEXT NOT NULL,
    stored_path TEXT NOT NULL,
    format TEXT NOT NULL CHECK (format IN ('csv', 'tsv', 'xlsx')),
    sha256 TEXT NOT NULL,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    rows INTEGER NOT NULL DEFAULT 0,
    cols INTEGER NOT NULL DEFAULT 0,
    profile_json TEXT NOT NULL DEFAULT '{}',
    source TEXT NOT NULL DEFAULT 'upload',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    UNIQUE(dataset_id, version_no)
);
CREATE INDEX IF NOT EXISTS idx_dataset_versions_dataset
    ON dataset_versions(dataset_id, version_no);
"""

MIGRATION_9_DOWN = """
DROP TABLE IF EXISTS dataset_versions;
DROP TABLE IF EXISTS datasets;
"""
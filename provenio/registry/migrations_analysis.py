"""PW-W2 分析运行、图件库与审计账本的表结构（迁移 10）。

analysis_runs：每次运行记录数据集与版本、配方、参数、状态、错误、方法学段落、
结果表/图件清单、摘要、输入哈希与耗时；
figures：图件卡（来源：快速出图 chart 或分析运行 run；存数据与参数，按需重绘）；
audit_log：追加式审计账本（运行、图件、报告、站点等动作自动记账）。
"""

from __future__ import annotations

MIGRATION_10 = """
CREATE TABLE IF NOT EXISTS analysis_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id INTEGER NOT NULL,
    dataset_version_id INTEGER,
    recipe_id TEXT NOT NULL,
    recipe_name TEXT NOT NULL DEFAULT '',
    recipe_version TEXT NOT NULL DEFAULT '1',
    params_json TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'running' CHECK (status IN ('running', 'ok', 'failed')),
    error TEXT NOT NULL DEFAULT '',
    methods TEXT NOT NULL DEFAULT '',
    summary_json TEXT NOT NULL DEFAULT '[]',
    tables_json TEXT NOT NULL DEFAULT '[]',
    figures_json TEXT NOT NULL DEFAULT '[]',
    warnings_json TEXT NOT NULL DEFAULT '[]',
    input_sha256 TEXT NOT NULL DEFAULT '',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    finished_at TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_analysis_runs_dataset ON analysis_runs(dataset_id, id);

CREATE TABLE IF NOT EXISTS figures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'chart' CHECK (source IN ('chart', 'run')),
    dataset_id INTEGER,
    dataset_version_id INTEGER,
    spec_json TEXT NOT NULL DEFAULT '{}',
    style TEXT NOT NULL DEFAULT 'paper',
    run_id INTEGER,
    figure_name TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_figures_dataset ON figures(dataset_id, id);

CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    entity_type TEXT NOT NULL,
    entity_id INTEGER NOT NULL DEFAULT 0,
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity_type, entity_id, id);
"""

MIGRATION_10_DOWN = """
DROP TABLE IF EXISTS audit_log;
DROP TABLE IF EXISTS figures;
DROP TABLE IF EXISTS analysis_runs;
"""

MIGRATION_12 = """
CREATE TABLE IF NOT EXISTS run_checks (
    run_id INTEGER PRIMARY KEY REFERENCES analysis_runs(id) ON DELETE CASCADE,
    status TEXT NOT NULL,
    verified INTEGER NOT NULL DEFAULT 0,
    total INTEGER NOT NULL DEFAULT 0,
    detail_json TEXT NOT NULL DEFAULT '{}',
    checked_at TEXT NOT NULL
);
"""

MIGRATION_12_DOWN = """
DROP TABLE IF EXISTS run_checks;
"""

MIGRATION_13 = """
CREATE TABLE IF NOT EXISTS run_executions (
    run_id INTEGER PRIMARY KEY REFERENCES analysis_runs(id) ON DELETE CASCADE,
    exit_code INTEGER NOT NULL DEFAULT 0,
    script_kind TEXT NOT NULL DEFAULT 'module',
    script TEXT NOT NULL DEFAULT '',
    command_json TEXT NOT NULL DEFAULT '[]',
    stdout_tail TEXT NOT NULL DEFAULT '',
    stderr_tail TEXT NOT NULL DEFAULT '',
    recorded_at TEXT NOT NULL
);
"""

MIGRATION_13_DOWN = """
DROP TABLE IF EXISTS run_executions;
"""

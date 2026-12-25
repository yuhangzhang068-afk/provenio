"""显式扫描根配置：热目录（工作区）与冷目录（外置卷）分开计时与报告。

配置文件（YAML）示例：

```yaml
project: 某项目
roots:
  - path: /Volumes/某卷/某目录
    mode: cold          # 冷目录：默认只在重新挂载或手动触发时扫描
    volume_uuid: 某卷-标识
    mount_hint: /Volumes/某卷
  - path: /绝对路径/工作区
    mode: hot           # 热目录：每次都扫描
```

规则：
- 扫描器不跟随符号链接，外置卷需显式写为扫描根；
- 冷目录默认跳过（`skipped`），卷重新挂载（设备标识变化）或手动触发时才扫描；
- 卷未挂载时标记"离线"，历史资产不删除；
- 热目录与冷目录分别计时并分别汇总。
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import yaml

from provenio.registry.scanner import ensure_project, scan_root
from provenio.registry.volumes import detect_volume, register_scan_root

HOT = "hot"
COLD = "cold"
MODES = (HOT, COLD)


@dataclass(frozen=True)
class ScanRootSpec:
    path: str
    project: str | None = None
    volume_uuid: str | None = None
    mount_hint: str | None = None
    ignore_globs: tuple[str, ...] = ()
    mode: str = HOT
    force: bool = False


def load_scan_config(path: str | Path) -> tuple[str | None, list[ScanRootSpec]]:
    """读取扫描根配置，返回 (默认项目名, 扫描根列表)。"""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("扫描根配置必须是 YAML 映射")
    default_project = data.get("project")
    specs: list[ScanRootSpec] = []
    for item in data.get("roots") or []:
        if isinstance(item, str):
            item = {"path": item}
        if not isinstance(item, dict) or not item.get("path"):
            raise ValueError("每个扫描根都需要 path")
        mode = str(item.get("mode") or HOT).lower()
        if mode not in MODES:
            raise ValueError(f"mode 只能是 {HOT} 或 {COLD}: {mode}")
        specs.append(
            ScanRootSpec(
                path=str(item["path"]),
                project=item.get("project") or default_project,
                volume_uuid=item.get("volume_uuid"),
                mount_hint=item.get("mount_hint"),
                ignore_globs=tuple(str(pattern) for pattern in (item.get("ignore_globs") or ())),
                mode=mode,
                force=bool(item.get("force", False)),
            )
        )
    return default_project, specs


def _stored_root(conn: sqlite3.Connection, project_id: int, path: Path) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT id, volume_uuid, mount_hint, device_id, online FROM scan_roots "
        "WHERE project_id=? AND path=?",
        (project_id, str(path)),
    ).fetchone()


def _cold_decision(
    conn: sqlite3.Connection,
    project_id: int,
    spec: ScanRootSpec,
    *,
    force_cold: bool,
) -> dict:
    """冷目录的扫描决策：手动触发、首次登记或检测到重新挂载时才扫描。"""
    path = Path(spec.path).expanduser().resolve(strict=False)
    stored = _stored_root(conn, project_id, path)
    if not path.exists() or not path.is_dir():
        return {"action": "offline", "reason": "卷未挂载"}
    detected_uuid, _ = detect_volume(path)
    if force_cold or spec.force:
        return {"action": "scan", "reason": "手动触发"}
    if stored is None:
        return {"action": "scan", "reason": "首次登记"}
    stored_device = stored["device_id"]
    if not stored_device:
        return {"action": "scan", "reason": "补记设备标识"}
    if detected_uuid and stored_device != detected_uuid:
        return {"action": "scan", "reason": "检测到卷重新挂载"}
    return {"action": "skip", "reason": "冷目录默认不扫描（需重新挂载或手动触发）"}


def scan_configured_roots(
    conn: sqlite3.Connection,
    config_path: str | Path,
    *,
    project: str | None = None,
    force_cold: bool = False,
    on_event: Callable[[dict], None] | None = None,
) -> dict:
    """按配置逐个扫描显式扫描根；热/冷目录分别计时汇总，冷目录默认跳过。

    `on_event` 在每个扫描根开始与结束时回调一次，便于界面做流式过程反馈。
    """
    default_project, specs = load_scan_config(config_path)
    roots: list[dict] = []
    for spec in specs:
        project_name = spec.project or project or default_project
        project_id = ensure_project(conn, project_name)
        path = Path(spec.path).expanduser().resolve(strict=False)
        started = time.perf_counter()
        decision = (
            {"action": "scan", "reason": "热目录每次扫描"}
            if spec.mode == HOT
            else _cold_decision(conn, project_id, spec, force_cold=force_cold)
        )
        entry: dict = {
            "path": str(path),
            "mode": spec.mode,
            "action": decision["action"],
            "reason": decision["reason"],
            "volume_uuid": spec.volume_uuid,
            "mount_hint": spec.mount_hint,
        }
        if on_event is not None:
            on_event({"phase": "start", "path": str(path), "mode": spec.mode, **decision})
        if decision["action"] == "scan":
            stats = scan_root(
                conn,
                path,
                project_id=project_id,
                ignore_globs=list(spec.ignore_globs) or None,
                volume_uuid=spec.volume_uuid,
                mount_hint=spec.mount_hint,
            )
            entry["state"] = "离线" if stats.offline else "在线"
            entry["stats"] = stats.to_dict()
        elif decision["action"] == "offline":
            register_scan_root(
                conn,
                project_id,
                path,
                ignore_globs=list(spec.ignore_globs) or None,
                volume_uuid=spec.volume_uuid,
                mount_hint=spec.mount_hint,
                online=False,
            )
            entry["state"] = "离线"
        else:
            register_scan_root(
                conn,
                project_id,
                path,
                ignore_globs=list(spec.ignore_globs) or None,
                volume_uuid=spec.volume_uuid,
                mount_hint=spec.mount_hint,
                online=True,
            )
            entry["state"] = "在线（未扫描）"
        entry["offline"] = entry.get("state") == "离线"
        entry["elapsed_s"] = round(time.perf_counter() - started, 3)
        roots.append(entry)
        if on_event is not None:
            on_event({"phase": "done", "root": entry})

    summary: dict = {"roots": roots, "elapsed_s": round(sum(r["elapsed_s"] for r in roots), 3)}
    for mode in MODES:
        bucket = [r for r in roots if r["mode"] == mode]
        summary[mode] = {
            "roots": len(bucket),
            "scanned": sum(1 for r in bucket if r["action"] == "scan"),
            "skipped": sum(1 for r in bucket if r["action"] == "skip"),
            "offline": sum(1 for r in bucket if r["action"] == "offline"),
            "elapsed_s": round(sum(r["elapsed_s"] for r in bucket), 3),
        }
    return summary

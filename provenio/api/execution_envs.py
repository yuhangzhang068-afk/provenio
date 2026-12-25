"""执行环境抽象（S3-W15）：「在哪里运行」可选——默认本机，预留远程服务器。

安全约束：档案库只保存远程配置的非敏感字段与「凭据环境变量名」，不保存任何密码、
密钥或令牌；API 请求模型拒绝多余字段；远程执行本轮为预留能力，选择远程会得到明确中文
提示而不是悄悄本机运行或假装远程运行。
"""

from __future__ import annotations

import os
import re
from typing import Any

LOCAL_KIND = "local"
REMOTE_KIND = "remote"
ENV_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]{1,60}$")


class EnvironmentError(ValueError):
    """执行环境配置或选择错误（中文消息直接展示给作者）。"""


def _row_to_dict(row) -> dict[str, Any]:
    kind = str(row["kind"])
    credential_env = str(row["credential_env"] or "")
    available = kind == LOCAL_KIND
    if kind == LOCAL_KIND:
        note = "默认本机运行，数据不离开这台电脑"
    elif not available:
        note = "预留的远程执行环境：仅保存连接配置，尚未启用远程传输；运行时请选择本机"
    else:
        note = ""
    if kind == REMOTE_KIND and credential_env:
        present = bool(os.environ.get(credential_env))
        credential_note = (
            f"环境变量 {credential_env} 已设置（值不保存、不回显）"
            if present
            else f"环境变量 {credential_env} 尚未设置（值不会写入档案库）"
        )
    elif kind == REMOTE_KIND:
        credential_note = "未指定凭据环境变量名"
    else:
        credential_note = ""
    return {
        "id": int(row["id"]),
        "kind": kind,
        "name": row["name"],
        "host": row["host"],
        "port": int(row["port"] or 0),
        "username": row["username"],
        "credential_env": credential_env,
        "credential_note": credential_note,
        "remote_dir": row["remote_dir"],
        "enabled": bool(row["enabled"]),
        "available": available,
        "note": note,
        "created_at": row["created_at"],
    }


def list_environments(conn) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT * FROM execution_environments ORDER BY CASE kind WHEN 'local' THEN 0 ELSE 1 END, id"
    ).fetchall()
    items = [_row_to_dict(row) for row in rows]
    return {"count": len(items), "items": items}


def default_environment(conn) -> dict[str, Any]:
    row = conn.execute(
        "SELECT * FROM execution_environments WHERE kind='local' ORDER BY id LIMIT 1"
    ).fetchone()
    if row is None:
        raise EnvironmentError("档案库缺少本机执行环境记录，请重新运行迁移")
    return _row_to_dict(row)


def get_environment(conn, environment_id: int) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM execution_environments WHERE id = ?", (int(environment_id),)
    ).fetchone()
    return _row_to_dict(row) if row else None


def create_remote(conn, payload: dict[str, Any]) -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    host = str(payload.get("host") or "").strip()
    username = str(payload.get("username") or "").strip()
    credential_env = str(payload.get("credential_env") or "").strip()
    remote_dir = str(payload.get("remote_dir") or "").strip()
    port = int(payload.get("port") or 22)
    if not name:
        raise EnvironmentError("请填写执行环境名称")
    if any(ch in name for ch in ("\n", "\r")):
        raise EnvironmentError("执行环境名称不能包含换行")
    if not host or any(ch.isspace() for ch in host):
        raise EnvironmentError("请填写主机地址（不能包含空白字符）")
    if port < 1 or port > 65535:
        raise EnvironmentError("端口需在 1 到 65535 之间")
    if not username or any(ch.isspace() for ch in username):
        raise EnvironmentError("请填写用户名（不能包含空白字符）")
    if not credential_env or not ENV_NAME_RE.fullmatch(credential_env):
        raise EnvironmentError(
            "凭据请填写环境变量名（大写字母开头，仅字母数字下划线，"
            "如 PROVENIO_REMOTE_KEY）；不接受明文密码或密钥"
        )
    if not remote_dir:
        raise EnvironmentError("请填写远端工作目录")
    if any(ch in remote_dir for ch in ("\n", "\r")):
        raise EnvironmentError("远端目录不能包含换行")
    exists = conn.execute(
        "SELECT 1 FROM execution_environments WHERE name = ?", (name,)
    ).fetchone()
    if exists:
        raise EnvironmentError(f"执行环境名称已存在：{name}")
    cur = conn.execute(
        "INSERT INTO execution_environments(kind, name, host, port, username, credential_env,"
        " remote_dir, enabled, created_at) VALUES ('remote', ?, ?, ?, ?, ?, ?, 0, datetime('now'))",
        (name, host, port, username, credential_env, remote_dir),
    )
    conn.commit()
    item = get_environment(conn, int(cur.lastrowid))
    assert item is not None
    return item


def delete_remote(conn, environment_id: int) -> bool:
    item = get_environment(conn, environment_id)
    if item is None:
        raise EnvironmentError(f"执行环境 {environment_id} 不存在")
    if item["kind"] == LOCAL_KIND:
        raise EnvironmentError("本机（默认）执行环境不可删除")
    conn.execute(
        "DELETE FROM execution_environments WHERE id = ? AND kind = 'remote'",
        (int(environment_id),),
    )
    conn.commit()
    return True


def resolve_for_run(conn, environment_id: int | None) -> dict[str, Any]:
    """解析运行环境；默认本机可用，远程当前为预留能力明确拒绝而不是静默回退。"""
    if environment_id is None:
        return default_environment(conn)
    item = get_environment(conn, int(environment_id))
    if item is None:
        raise EnvironmentError(f"执行环境 {environment_id} 不存在")
    if item["kind"] == REMOTE_KIND:
        raise EnvironmentError(
            "远程执行环境为预留能力，尚未启用远程传输；请切换回「本机（默认）」运行，数据不离开这台电脑"
        )
    return item


__all__ = [
    "EnvironmentError",
    "LOCAL_KIND",
    "REMOTE_KIND",
    "create_remote",
    "default_environment",
    "delete_remote",
    "get_environment",
    "list_environments",
    "resolve_for_run",
]

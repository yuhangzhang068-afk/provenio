# ruff: noqa: E501
"""AI 通道策略：C0 仅检索 / C1 本机小模型 / C2 部署方自有 API 配置；
预算、降级、一键停用；默认不联网。
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path.home() / ".config" / "provenio" / "models.json"
_c1_lock = threading.Lock()
_c1_state: dict[str, Any] = {"model_id": None, "model": None, "tokenizer": None}


class ChannelUnavailable(RuntimeError):
    """通道不可用/被停用/超预算；调用方应退回 C0 抽取式答案。"""


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def config_path() -> Path:
    return Path(os.environ.get("PROVENIO_AI_CONFIG", str(DEFAULT_CONFIG_PATH))).expanduser()


def load_config() -> dict[str, Any]:
    path = config_path()
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _channel_config(channel: str) -> dict[str, Any]:
    cfg = load_config()
    section = cfg.get(channel)
    return section if isinstance(section, dict) else {}


def setting_get(conn, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM ai_settings WHERE key=?", (key,)).fetchone()
    return str(row["value"]) if row else default


def setting_set(conn, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO ai_settings(key, value, updated_at) VALUES (?, ?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
        (key, value, _now()),
    )
    conn.commit()


def channel_disabled(conn, channel: str) -> bool:
    return setting_get(conn, f"disabled.{channel}", "0") in ("1", "true", "True")


def set_channel_disabled(conn, channel: str, disabled: bool) -> dict[str, Any]:
    if channel not in {"c1", "c2"}:
        raise ValueError("只能停用/启用 c1、c2")
    setting_set(conn, f"disabled.{channel}", "1" if disabled else "0")
    return {"channel": channel, "disabled": disabled}


def _today_prefix() -> str:
    return datetime.now().astimezone().date().isoformat()


def usage_today(conn, channel: str) -> dict[str, Any]:
    prefix = f"{_today_prefix()}%"
    row = conn.execute(
        "SELECT COUNT(*) AS calls, COALESCE(SUM(cost_usd), 0) AS cost, COALESCE(SUM(tokens_in), 0) AS tin, COALESCE(SUM(tokens_out), 0) AS tout "
        "FROM ai_usage WHERE channel = ? AND created_at LIKE ?",
        (channel, prefix),
    ).fetchone()
    return {
        "calls": int(row["calls"] or 0),
        "cost_usd": round(float(row["cost"] or 0), 6),
        "tokens_in": int(row["tin"] or 0),
        "tokens_out": int(row["tout"] or 0),
    }


def check_budget(conn, channel: str) -> tuple[bool, str]:
    if channel_disabled(conn, channel):
        return False, f"{channel} 已被用户一键停用"
    cfg = _channel_config(channel)
    limit_calls = int(cfg.get("max_calls_per_day") or (200 if channel == "c1" else 100))
    usage = usage_today(conn, channel)
    if usage["calls"] >= limit_calls:
        return False, f"{channel} 今日调用已达上限 {limit_calls}（预算耗尽）"
    max_cost = cfg.get("max_cost_usd")
    if max_cost is not None:
        try:
            if usage["cost_usd"] >= float(max_cost):
                return False, f"{channel} 今日费用已达上限 ${float(max_cost):.2f}"
        except (TypeError, ValueError):
            pass
    return True, ""


def record_usage(
    conn,
    *,
    channel: str,
    model: str,
    duration_ms: int,
    input_chars: int = 0,
    output_chars: int = 0,
    tokens_in: int = 0,
    tokens_out: int = 0,
    cost_usd: float = 0.0,
    fallback: str = "",
    reason: str = "",
) -> None:
    conn.execute(
        "INSERT INTO ai_usage (channel, model, duration_ms, input_chars, output_chars, tokens_in, tokens_out, cost_usd, fallback, reason, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (channel, model, duration_ms, input_chars, output_chars, tokens_in, tokens_out, round(cost_usd, 8), fallback, reason[:300], _now()),
    )
    conn.commit()


def _resolve_local_model() -> tuple[str, str]:
    cfg = _channel_config("c1")
    model_ref = os.environ.get("PROVENIO_LOCAL_LLM_MODEL", "").strip() or str(cfg.get("model") or "").strip()
    if not model_ref:
        return "", "未配置本地小模型（设置 models.json 的 c1.model 或 PROVENIO_LOCAL_LLM_MODEL）"
    candidate = Path(model_ref).expanduser()
    if candidate.exists():
        return str(candidate), ""
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
    try:
        from huggingface_hub import snapshot_download

        resolved = snapshot_download(model_ref, local_files_only=True)
        return str(resolved), ""
    except Exception as exc:
        return "", f"本地未缓存模型 {model_ref}：{str(exc)[:120]}"


def _c1_status() -> tuple[bool, str, str]:
    cfg = _channel_config("c1")
    try:
        import mlx_lm  # noqa: F401
    except Exception:
        return False, "", "未安装本地推理运行时 mlx-lm"
    model_path, reason = _resolve_local_model()
    if not model_path or reason:
        return False, "", reason
    if cfg.get("enabled") is False and not os.environ.get("PROVENIO_LOCAL_LLM_MODEL"):
        return False, model_path, "c1 在 models.json 中未启用"
    return True, model_path, ""


def call_c1(conn, question: str, chunks: list[dict[str, str]]) -> dict[str, Any]:
    ok, reason = check_budget(conn, "c1")
    if not ok:
        raise ChannelUnavailable(reason)
    available, model_path, why = _c1_status()
    if not available:
        raise ChannelUnavailable(why or "C1 本地小模型不可用")
    started = time.monotonic()
    prompt = _grounded_prompt(question, chunks)
    with _c1_lock:
        if _c1_state["model_id"] != model_path:
            from mlx_lm import load

            model, tokenizer = load(model_path)
            _c1_state.update({"model_id": model_path, "model": model, "tokenizer": tokenizer})
        from mlx_lm import generate

        answer = generate(
            _c1_state["model"],
            _c1_state["tokenizer"],
            prompt=prompt,
            max_tokens=int(_channel_config("c1").get("max_tokens") or 180),
            verbose=False,
        )
    duration_ms = int((time.monotonic() - started) * 1000)
    text = str(answer or "").strip()
    if not text:
        raise ChannelUnavailable("本地小模型返回空回答")
    record_usage(
        conn,
        channel="c1",
        model=Path(model_path).name,
        duration_ms=duration_ms,
        input_chars=len(prompt),
        output_chars=len(text),
        tokens_in=max(1, len(prompt) // 2),
        tokens_out=max(1, len(text) // 2),
    )
    return {"text": text, "model": model_path, "duration_ms": duration_ms}


def _grounded_prompt(question: str, chunks: list[dict[str, str]]) -> str:
    lines = ["你只能依据下列编号资料回答；每句话都要在句末注明来源编号，如 [C1]。", "资料不足或没有依据时，只输出：资料里没有。", "禁止编造资料中没有的数字、文件名或结论，用简洁中文回答。", "", "资料："]
    for chunk in chunks:
        lines.append(f"[{chunk['id']}] {chunk['text']}")
    lines += ["", f"问题：{question}", "回答："]
    return "\n".join(lines)


def _c2_status() -> tuple[bool, str, str]:
    cfg = _channel_config("c2")
    if not cfg.get("enabled"):
        return False, "", "C2 未配置（默认关闭，由部署方在 models.json 配置后启用）"
    base_url = str(cfg.get("base_url") or "").strip().rstrip("/")
    model = str(cfg.get("model") or "").strip()
    key = str(cfg.get("key") or "").strip()
    if not base_url or not model or not key:
        return False, "", "C2 缺少 base_url/model/key"
    parsed = urllib.parse.urlparse(base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False, "", "C2 base_url 必须是 http(s) 地址"
    return True, f"{parsed.scheme}://{parsed.netloc}", ""


def _c2_endpoint(base_url: str) -> str:
    base = base_url.rstrip("/")
    return base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")


def call_c2(conn, question: str, chunks: list[dict[str, str]]) -> dict[str, Any]:
    ok, reason = check_budget(conn, "c2")
    if not ok:
        raise ChannelUnavailable(reason)
    available, origin, why = _c2_status()
    if not available:
        raise ChannelUnavailable(why)
    cfg = _channel_config("c2")
    base_url = str(cfg.get("base_url")).rstrip("/")
    endpoint = _c2_endpoint(base_url)
    parsed_endpoint = urllib.parse.urlparse(endpoint)
    if f"{parsed_endpoint.scheme}://{parsed_endpoint.netloc}" != origin:
        raise ChannelUnavailable("C2 只允许访问配置的同一来源地址")
    started = time.monotonic()
    prompt = _grounded_prompt(question, chunks)
    payload = {
        "model": cfg.get("model"),
        "messages": [
            {"role": "system", "content": "你是受引用约束的科研台账助手；只依据资料回答并标注 [C#]，不得编造。"},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0,
        "max_tokens": int(cfg.get("max_tokens") or 220),
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {cfg.get('key')}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=float(cfg.get("timeout_s") or 30)) as resp:  # 仅部署方配置端点
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        raise ChannelUnavailable(f"C2 调用失败：{type(exc).__name__}") from exc
    choices = data.get("choices") or []
    text = str(((choices[0] if choices else {}).get("message") or {}).get("content") or "").strip()
    if not text:
        raise ChannelUnavailable("C2 返回空回答")
    duration_ms = int((time.monotonic() - started) * 1000)
    usage = data.get("usage") or {}
    tokens_in = int(usage.get("prompt_tokens") or max(1, len(prompt) // 2))
    tokens_out = int(usage.get("completion_tokens") or max(1, len(text) // 2))
    price_in = float(cfg.get("price_in_per_1k_usd") or 0)
    price_out = float(cfg.get("price_out_per_1k_usd") or 0)
    cost = (tokens_in / 1000) * price_in + (tokens_out / 1000) * price_out
    record_usage(
        conn,
        channel="c2",
        model=str(cfg.get("model")),
        duration_ms=duration_ms,
        input_chars=len(prompt),
        output_chars=len(text),
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        cost_usd=cost,
    )
    return {"text": text, "model": str(cfg.get("model")), "duration_ms": duration_ms, "cost_usd": cost}


def channel_modes(conn) -> list[dict[str, Any]]:
    modes: list[dict[str, Any]] = [
        {
            "id": "retrieve",
            "tier": "C0",
            "label": "仅检索（默认，零算力）",
            "available": True,
            "note": "只返回原文摘录与引用，不生成任何句子；不联网",
            "usage_today": usage_today(conn, "c0"),
        }
    ]
    c1_ok, _model_path, c1_note = _c1_status()
    c1_disabled = channel_disabled(conn, "c1")
    modes.append(
        {
            "id": "local_llm",
            "tier": "C1",
            "label": "本机小模型（≤4B 量化，可选）",
            "available": bool(c1_ok and not c1_disabled),
            "enabled": not c1_disabled,
            "note": (
                "已被用户停用"
                if c1_disabled
                else (c1_note or "本机推理；不联网；生成内容经 crosscheck 核查，未通过自动退回 C0")
            ),
            "usage_today": usage_today(conn, "c1"),
        }
    )
    c2_ok, _origin, c2_note = _c2_status()
    c2_disabled = channel_disabled(conn, "c2")
    modes.append(
        {
            "id": "deployer_api",
            "tier": "C2",
            "label": "部署方自有 API（默认关闭）",
            "available": bool(c2_ok and not c2_disabled),
            "enabled": not c2_disabled,
            "note": (
                "已被用户停用"
                if c2_disabled
                else (c2_note or "仅访问部署方在 models.json 配置的同一端点；密钥只从该文件读取")
            ),
            "usage_today": usage_today(conn, "c2"),
        }
    )
    modes.append(
        {
            "id": "external",
            "tier": "DISABLED",
            "label": "外部云端模型（永久关闭）",
            "available": False,
            "enabled": False,
            "note": "含未发表研究数据，外部通用云端模型永久默认关闭",
        }
    )
    return modes

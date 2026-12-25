"""文献元数据适配器（TL1.3）：子进程调用 public_literature.py，解析 JSON 并按来源归一化。"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

DEFAULT_TIMEOUT_S = 20.0
MIN_INTERVAL_S = {
    "pubmed": 0.34,
    "europe_pmc": 1.0,
    "crossref": 0.5,
    "openalex": 0.2,
    "semantic_scholar": 1.0,
    "verify": 1.0,
}
EXPECTED_SOURCES = ("europe_pmc", "pubmed_doi_lookup", "pubmed", "crossref")

_last_call: dict[str, float] = {}


@dataclass(frozen=True)
class AdapterResult:
    ok: bool
    payload: dict
    error_code: str = ""
    detail: str = ""


@dataclass(frozen=True)
class BatchVerifyReport:
    results: dict[str, AdapterResult]
    batches: list[dict[str, Any]]
    unverified: list[str]


def reset_rate_limits() -> None:
    _last_call.clear()


def _throttle(
    provider: str,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> None:
    interval = MIN_INTERVAL_S.get(provider, 1.0)
    now = clock()
    last = _last_call.get(provider)
    if last is not None:
        wait = interval - (now - last)
        if wait > 0:
            sleep(wait)
            now += wait
    _last_call[provider] = now


def _run_json_command(
    command: list[str],
    *,
    timeout_s: float,
    runner: Callable[..., subprocess.CompletedProcess],
) -> AdapterResult:
    try:
        proc = runner(command, capture_output=True, text=True, timeout=timeout_s)
    except subprocess.TimeoutExpired:
        return AdapterResult(False, {}, "timeout", f"timeout after {timeout_s}s")
    except OSError as exc:
        return AdapterResult(False, {}, "exec_error", str(exc)[:200])
    if proc.returncode != 0:
        detail = (proc.stderr or "").strip()[:200]
        return AdapterResult(False, {}, "nonzero_exit", detail or f"exit {proc.returncode}")
    try:
        payload = json.loads(proc.stdout or "")
    except json.JSONDecodeError as exc:
        return AdapterResult(False, {}, "invalid_json", str(exc)[:200])
    if not isinstance(payload, dict):
        return AdapterResult(False, {}, "invalid_json", "top-level JSON 不是对象")
    return AdapterResult(True, payload)


def verify_identifier(
    identifier: str,
    *,
    script: str | Path,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> AdapterResult:
    _throttle("verify", sleep, clock)
    command = [sys.executable, str(script), "verify", identifier]
    return _run_json_command(command, timeout_s=timeout_s, runner=runner)


def search_literature(
    query: str,
    *,
    provider: str,
    limit: int = 5,
    script: str | Path,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> AdapterResult:
    _throttle(provider, sleep, clock)
    command = [
        sys.executable,
        str(script),
        "search",
        query,
        "--provider",
        provider,
        "--limit",
        str(limit),
    ]
    return _run_json_command(command, timeout_s=timeout_s, runner=runner)


def verify_identifiers_in_batches(
    identifiers: list[str],
    *,
    script: str | Path,
    batch_size: int = 5,
    batch_timeout_s: float = 120.0,
    call_timeout_s: float = 45.0,
    retry: int = 1,
    runner: Callable[..., subprocess.CompletedProcess] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> BatchVerifyReport:
    """分批核验 DOI：每批 ≤batch_size，单批总超时 batch_timeout_s，失败批重试 retry 次。"""
    if batch_size < 1:
        raise ValueError("batch_size 必须 >= 1")
    if batch_timeout_s <= 0 or call_timeout_s <= 0:
        raise ValueError("timeout 必须 > 0")
    if retry < 0:
        raise ValueError("retry 不能为负")
    unique_ids = list(dict.fromkeys(identifiers))
    results: dict[str, AdapterResult] = {}
    batches: list[dict[str, Any]] = []

    def run_stage(items: list[str], stage: str) -> list[str]:
        stage_failed: list[str] = []
        for offset in range(0, len(items), batch_size):
            chunk = items[offset : offset + batch_size]
            started = clock()
            deadline = started + batch_timeout_s
            failures: list[dict[str, str]] = []
            for identifier in chunk:
                remaining = deadline - clock()
                if remaining <= 0:
                    failures.append(
                        {"identifier": identifier, "error_code": "batch_timeout"}
                    )
                    continue
                result = verify_identifier(
                    identifier,
                    script=script,
                    timeout_s=min(call_timeout_s, remaining),
                    runner=runner,
                    sleep=sleep,
                    clock=clock,
                )
                if result.ok:
                    results[identifier] = result
                else:
                    failures.append(
                        {"identifier": identifier, "error_code": result.error_code}
                    )
            batches.append(
                {
                    "stage": stage,
                    "size": len(chunk),
                    "elapsed_s": round(max(0.0, clock() - started), 3),
                    "failed": failures,
                }
            )
            stage_failed.extend(item["identifier"] for item in failures)
        return stage_failed

    failed = run_stage(unique_ids, "initial")
    for attempt in range(1, retry + 1):
        if not failed:
            break
        failed = run_stage(failed, f"retry_{attempt}")
    unverified = [identifier for identifier in unique_ids if identifier not in results]
    return BatchVerifyReport(results=results, batches=batches, unverified=unverified)


def _raw_status(value: Any) -> str:
    if isinstance(value, dict):
        if isinstance(value.get("status"), str):
            return value["status"]
        statuses = [
            item.get("status")
            for item in value.values()
            if isinstance(item, dict) and isinstance(item.get("status"), str)
        ]
        if any(str(s).lower() in {"ok", "success"} for s in statuses):
            return "ok"
        return str(statuses[0]) if statuses else "missing"
    if isinstance(value, str):
        return value
    return "missing"


def classify_source_status(raw_status: str) -> str:
    value = (raw_status or "").lower()
    if value in {"ok", "success"}:
        return "ok"
    if "timeout" in value or "timed_out" in value:
        return "timeout"
    if "unavailable" in value or "network" in value:
        return "unavailable"
    return "error"


def _first_str(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        for item in value:
            if isinstance(item, str) and item.strip():
                return item.strip()
    return ""


def _extract_authors(record: dict) -> list[str]:
    authors = record.get("author")
    if not isinstance(authors, list):
        return []
    result: list[str] = []
    for item in authors:
        if isinstance(item, str) and item.strip():
            result.append(item.strip())
        elif isinstance(item, dict):
            name = item.get("name") or " ".join(
                str(part).strip() for part in (item.get("given"), item.get("family")) if part
            )
            if name and str(name).strip():
                result.append(str(name).strip())
    return result


def _extract_year(record: dict) -> int | None:
    for key in ("year", "issued", "published-print", "published-online", "published"):
        value = record.get(key)
        if isinstance(value, int):
            return value
        if isinstance(value, str):
            match = re.match(r"\d{4}", value)
            return int(match.group(0)) if match else None
        if isinstance(value, dict):
            parts = value.get("date-parts")
            if isinstance(parts, list) and parts and isinstance(parts[0], list) and parts[0]:
                try:
                    return int(parts[0][0])
                except (TypeError, ValueError):
                    continue
    return None


def _crossref_record(raw_sources: dict) -> dict | None:
    crossref = raw_sources.get("crossref")
    if not isinstance(crossref, dict):
        return None
    if isinstance(crossref.get("status"), str):
        entries = [crossref]
    else:
        entries = [value for value in crossref.values() if isinstance(value, dict)]
    for entry in entries:
        if _raw_status(entry).lower() not in {"ok", "success"}:
            continue
        record = entry.get("record")
        if isinstance(record, dict):
            return record
    return None


def _extract_metadata(
    payload: dict, raw_sources: dict, normalized_sources: dict
) -> dict:
    metadata: dict[str, Any] = {
        "doi": None,
        "pmid": None,
        "title": "",
        "authors": [],
        "year": None,
        "venue": "",
    }
    pubmed_record: dict = {}
    if normalized_sources.get("pubmed", {}).get("status") == "ok":
        pubmed = raw_sources.get("pubmed")
        records = pubmed.get("records") if isinstance(pubmed, dict) else None
        if isinstance(records, list) and records and isinstance(records[0], dict):
            pubmed_record = records[0]
    crossref_record = _crossref_record(raw_sources) or {}

    if pubmed_record:
        metadata["title"] = _first_str(pubmed_record.get("title"))
        metadata["year"] = _extract_year(pubmed_record)
        metadata["venue"] = str(pubmed_record.get("journal") or "").strip()
        pmid = pubmed_record.get("pmid")
        metadata["pmid"] = str(pmid) if pmid else None
        authors = _extract_authors(pubmed_record)
        if authors:
            metadata["authors"] = authors
        doi = pubmed_record.get("doi")
        if doi:
            metadata["doi"] = str(doi).strip().lower()

    if crossref_record:
        if not metadata["title"]:
            metadata["title"] = _first_str(crossref_record.get("title"))
        if not metadata["venue"]:
            metadata["venue"] = _first_str(crossref_record.get("container-title")) or str(
                crossref_record.get("journal") or ""
            ).strip()
        if metadata["year"] is None:
            metadata["year"] = _extract_year(crossref_record)
        if not metadata["authors"]:
            metadata["authors"] = _extract_authors(crossref_record)
        if not metadata["pmid"] and crossref_record.get("pmid"):
            metadata["pmid"] = str(crossref_record["pmid"])
        if not metadata["doi"]:
            doi = crossref_record.get("DOI") or crossref_record.get("doi")
            if doi:
                metadata["doi"] = str(doi).strip().lower()

    if not metadata["doi"] and payload.get("kind") == "doi" and payload.get("identifier"):
        metadata["doi"] = str(payload["identifier"]).strip().lower()
    return metadata


NOTICE_PRIORITY = ("retracted", "concern", "corrected")


def _pick_notice(found: set[str]) -> str:
    for value in NOTICE_PRIORITY:
        if value in found:
            return value
    return ""


def _classify_pubmed_notice(record: dict) -> str:
    """从 PubMed 记录的 publication_types 与 linked_notices 归类通知。"""
    found: set[str] = set()
    publication_types = record.get("publication_types")
    if isinstance(publication_types, list):
        for item in publication_types:
            if not isinstance(item, str):
                continue
            value = item.lower()
            if "retract" in value:
                found.add("retracted")
            elif "concern" in value:
                found.add("concern")
            elif "erratum" in value or "correction" in value or "corrected" in value:
                found.add("corrected")
    linked_notices = record.get("linked_notices")
    if isinstance(linked_notices, list):
        for notice in linked_notices:
            if not isinstance(notice, dict):
                continue
            value = str(notice.get("type") or "").lower()
            if "retract" in value:
                found.add("retracted")
            elif "concern" in value:
                found.add("concern")
            elif "erratum" in value or "correction" in value or "updatein" in value:
                found.add("corrected")
    return _pick_notice(found)


def _classify_crossref_notice(record: dict) -> str:
    """从 Crossref record.updated_by 归类通知（retraction/correction/concern）。"""
    found: set[str] = set()
    updated_by = record.get("updated_by")
    if isinstance(updated_by, list):
        for item in updated_by:
            if isinstance(item, dict):
                value = str(item.get("type") or item.get("label") or "").lower()
            else:
                value = str(item).lower()
            if "retract" in value:
                found.add("retracted")
            elif "concern" in value:
                found.add("concern")
            elif "correction" in value or "erratum" in value:
                found.add("corrected")
    return _pick_notice(found)


def _extract_notices(raw_sources: dict, normalized_sources: dict) -> dict[str, str]:
    notices = {name: "" for name in normalized_sources}
    if normalized_sources.get("pubmed", {}).get("status") == "ok":
        pubmed = raw_sources.get("pubmed")
        records = pubmed.get("records") if isinstance(pubmed, dict) else None
        if isinstance(records, list) and records and isinstance(records[0], dict):
            notices["pubmed"] = _classify_pubmed_notice(records[0])
    if normalized_sources.get("crossref", {}).get("status") == "ok":
        record = _crossref_record(raw_sources)
        if record:
            notices["crossref"] = _classify_crossref_notice(record)
    return notices


def normalize_verify_payload(payload: dict, *, checked_at: str) -> dict:
    """把脚本 verify 输出归一化为逐来源状态、通知类别与题录字段，供档案层写入。"""
    raw_sources = payload.get("sources")
    if not isinstance(raw_sources, dict):
        raw_sources = {}
    names = list(EXPECTED_SOURCES) + [
        name for name in raw_sources if name not in EXPECTED_SOURCES
    ]
    normalized_sources: dict[str, dict] = {}
    for name in names:
        if name in raw_sources:
            raw = _raw_status(raw_sources.get(name))
        else:
            raw = "missing"
        normalized_sources[name] = {
            "status": classify_source_status(raw),
            "raw_status": raw,
            "checked_at": checked_at,
            "notice": "",
        }
    notices = _extract_notices(raw_sources, normalized_sources)
    for name, notice in notices.items():
        normalized_sources[name]["notice"] = notice
    metadata = _extract_metadata(payload, raw_sources, normalized_sources)
    return {
        "checked_at": checked_at,
        "identity_conflict": bool(payload.get("identity_conflict", False)),
        "notice_scope": str(payload.get("notice_scope") or ""),
        "sources": normalized_sources,
        "metadata": metadata,
    }

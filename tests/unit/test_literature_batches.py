"""TL1.5b 分批核验测试（离线假子进程）。"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from provenio.adapters.literature import (
    reset_rate_limits,
    verify_identifiers_in_batches,
)

FIXTURE_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "literature"


@pytest.fixture(autouse=True)
def _clear_rate_limits():
    reset_rate_limits()
    yield
    reset_rate_limits()


def load_ok() -> str:
    return (FIXTURE_DIR / "verify_success.json").read_text(encoding="utf-8")


def make_runner(fail_ids: set[str], calls: list[str] | None = None, clock=None, slow=0.0):
    payload = load_ok()

    def runner(command, **kwargs):
        ident = command[-1]
        if calls is not None:
            calls.append(ident)
        if clock is not None and slow:
            clock[0] += slow
        if ident in fail_ids:
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="fail")
        return subprocess.CompletedProcess(command, 0, stdout=payload, stderr="")

    return runner


@pytest.mark.unit
def test_batches_split_by_five_and_retry_failed_once(tmp_path: Path) -> None:
    identifiers = [f"10.9999/fake.{i}" for i in range(7)]
    calls: list[str] = []
    report = verify_identifiers_in_batches(
        identifiers,
        script=tmp_path / "fake.py",
        batch_size=5,
        batch_timeout_s=120.0,
        call_timeout_s=45.0,
        retry=1,
        runner=make_runner({"10.9999/fake.3"}, calls),
        sleep=lambda _: None,
        clock=lambda: 1.0,
    )
    assert [batch["size"] for batch in report.batches] == [5, 2, 1]
    assert [batch["stage"] for batch in report.batches] == [
        "initial",
        "initial",
        "retry_1",
    ]
    assert report.batches[0]["failed"] == [
        {"identifier": "10.9999/fake.3", "error_code": "nonzero_exit"}
    ]
    assert report.batches[2]["failed"] == [
        {"identifier": "10.9999/fake.3", "error_code": "nonzero_exit"}
    ]
    assert len(report.results) == 6
    assert report.unverified == ["10.9999/fake.3"]
    assert calls.count("10.9999/fake.3") == 2
    assert all(size <= 5 for size in (batch["size"] for batch in report.batches))


@pytest.mark.unit
def test_retry_success_clears_failure_and_dedupes_identifiers(tmp_path: Path) -> None:
    attempts: dict[str, int] = {}

    def flaky_runner(command, **kwargs):
        ident = command[-1]
        attempts[ident] = attempts.get(ident, 0) + 1
        if ident == "10.9999/flaky" and attempts[ident] == 1:
            return subprocess.CompletedProcess(command, 1, stdout="", stderr="temporary")
        return subprocess.CompletedProcess(command, 0, stdout=load_ok(), stderr="")

    report = verify_identifiers_in_batches(
        ["10.9999/flaky", "10.9999/ok", "10.9999/flaky"],
        script=tmp_path / "fake.py",
        runner=flaky_runner,
        sleep=lambda _: None,
        clock=lambda: 2.0,
    )
    assert sorted(report.results) == ["10.9999/flaky", "10.9999/ok"]
    assert report.unverified == []
    assert attempts["10.9999/flaky"] == 2
    assert attempts["10.9999/ok"] == 1
    assert [b["stage"] for b in report.batches] == ["initial", "retry_1"]


@pytest.mark.unit
def test_batch_deadline_skips_remaining_and_marks_batch_timeout(tmp_path: Path) -> None:
    now = [0.0]

    def slow_runner(command, **kwargs):
        ident = command[3] if len(command) >= 4 and command[2] == "verify" else command[-1]
        if ident == "10.9999/slow":
            now[0] += 130.0
        else:
            now[0] += 1.0
        return subprocess.CompletedProcess(command, 0, stdout=load_ok(), stderr="")

    report = verify_identifiers_in_batches(
        ["10.9999/slow", "10.9999/b", "10.9999/c"],
        script=tmp_path / "fake.py",
        batch_size=3,
        batch_timeout_s=120.0,
        call_timeout_s=45.0,
        retry=1,
        runner=slow_runner,
        sleep=lambda _: None,
        clock=lambda: now[0],
    )
    initial = report.batches[0]
    assert initial["stage"] == "initial"
    assert [item["error_code"] for item in initial["failed"]] == [
        "batch_timeout",
        "batch_timeout",
    ]
    assert len(report.results) == 3
    assert report.unverified == []
    assert report.batches[1]["stage"] == "retry_1"
    assert report.batches[1]["failed"] == []


@pytest.mark.unit
def test_batches_validate_arguments_and_missing_fixture_shape(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        verify_identifiers_in_batches([], script=tmp_path / "x.py", batch_size=0)
    with pytest.raises(ValueError):
        verify_identifiers_in_batches([], script=tmp_path / "x.py", batch_timeout_s=0)
    with pytest.raises(ValueError):
        verify_identifiers_in_batches([], script=tmp_path / "x.py", call_timeout_s=-1)
    with pytest.raises(ValueError):
        verify_identifiers_in_batches([], script=tmp_path / "x.py", retry=-1)
    payload = json.loads(load_ok())
    assert payload["kind"] == "doi"

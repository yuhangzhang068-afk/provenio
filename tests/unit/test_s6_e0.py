"""S6 E0 回归：数据库路径守卫、仓库卫生与真实交付契约读取。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from provenio.adapters.gate_guard import probe_biodataguard, run_biodataguard
from provenio.adapters.omicsflow_contract import inspect_package
from provenio.adapters.omicsflow_modalities import build_args, resolve_command
from provenio.registry.migrations import connect, init_db

ROOT = Path(__file__).resolve().parents[2]
DEMO_READY = ROOT.parent / "omicsflow" / "demo_ready"


@pytest.mark.unit
def test_connect_rejects_connection_and_does_not_create_weird_file(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "ok.db")
    try:
        with pytest.raises(TypeError, match="sqlite3.Connection"):
            connect(conn)
        with pytest.raises(TypeError, match="sqlite3.Connection"):
            init_db(conn)
    finally:
        conn.close()
    assert not [p for p in tmp_path.iterdir() if p.name.startswith("<sqlite3.Connection")]


@pytest.mark.unit
def test_repo_hygiene_script_passes() -> None:
    import subprocess
    import sys

    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_repo_hygiene.py")],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "0 个误生成文件" in proc.stdout


@pytest.mark.contract
@pytest.mark.parametrize(
    ("name", "modality", "figures", "pngs"),
    [
        ("amplicon_dietswap", "microbiome_16s", 18, 18),
        ("metabolomics_nutrimouse", "metabolomics", 13, 13),
        ("rnaseq_o19", "bulk_rnaseq", 15, 15),
        ("omt_public_mirror", "bulk_rnaseq", 2, 2),
    ],
)
def test_real_demo_ready_packages_read(name: str, modality: str, figures: int, pngs: int) -> None:
    package = DEMO_READY / name / "delivery"
    if not package.is_dir():
        pytest.skip("同级 omicsflow/demo_ready 不存在")
    result = inspect_package(package)
    assert result["delivery_present"] is True
    assert result["modality"] == modality
    assert result["figure_count"] == figures
    assert sum(1 for f in result["figures"] if f["png_exists"]) == pngs
    assert result["report_path"]
    assert len(result["levels"]) >= 6
    titles = [f["title"] for f in result["figures"]]
    assert all(titles)


@pytest.mark.contract
def test_scrna_spatial_cli_contract_args() -> None:
    if resolve_command("scrna")[0] is None or resolve_command("spatial")[0] is None:
        pytest.skip("本机找不到可用的 OmicsFlow 命令（scrna/spatial），契约参数无法组装")
    args = build_args(
        "scrna",
        input_path="/tmp/in",
        out_dir="/tmp/out",
        group_column="group",
        name="demo",
        extra_args=[
            "--observations", "/tmp/obs.tsv", "--sample-column", "sample",
            "--batch-column", "batch", "--reference", "Ctrl", "--target", "Treat",
            "--seed", "123", "--subsample", "5000", "--organism", "human",
        ],
    )
    assert args[-2:] == ["--organism", "human"]
    assert "--observations" in args and "--subsample" in args
    spatial = build_args(
        "spatial", input_path="/tmp/in", out_dir="/tmp/out",
        extra_args=["--annotations", "/tmp/a.tsv", "--n-clusters", "7"],
    )
    assert "--annotations" in spatial and "--n-clusters" in spatial


@pytest.mark.contract
def test_biodataguard_real_probe_and_run(tmp_path: Path) -> None:
    probe = probe_biodataguard()
    if not probe.get("available"):
        pytest.skip("未找到 BioDataGuard")
    root = Path(probe.get("root") or "")
    config = root / "configs" / "example_clean.yaml"
    if not config.is_file():
        pytest.skip("BioDataGuard 示例配置不存在")
    result = run_biodataguard(config, tmp_path / "out", timeout=300)
    assert result["engine"] == "biodataguard"
    assert result["returncode"] == 0
    assert result["status"] == "passed"
    assert result["report_path"]

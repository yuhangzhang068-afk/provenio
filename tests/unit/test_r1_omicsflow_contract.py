"""R1：OmicsFlow 新交付契约、图件 manifest 与单细胞/空间模态适配。"""

# ruff: noqa: E501

from __future__ import annotations

import json
import stat
from pathlib import Path

import pytest

from provenio.adapters.omicsflow_contract import (
    DeliveryContractError,
    canonical_level,
    inspect_package,
    read_figures,
)
from provenio.adapters.omicsflow_modalities import (
    ModalityError,
    build_args,
    probe_modalities,
    resolve_command,
    run_modality,
)


def _write_package(root: Path, *, new_skeleton: bool = True) -> Path:
    pkg = root / "pkg"
    pkg.mkdir(parents=True)
    if new_skeleton:
        qc = pkg / "02.QC"
        diff = pkg / "04.Differential"
        sup = pkg / "98.SupFile"
        rep = pkg / "99.Report"
    else:
        qc = pkg / "1.QC"
        diff = pkg / "4.Differential"
        sup = pkg / "0.SupFile"
        rep = pkg / "6.Report"
    for d in (qc, diff, sup, rep):
        d.mkdir(parents=True)
    (qc / "qc.tsv").write_text("sample\treads\nS1\t100\n", encoding="utf-8")
    (sup / "inputs.txt").write_text("x\n", encoding="utf-8")
    (diff / "contrast.tsv").write_text("gene_id\tpadj\nG1\t0.01\n", encoding="utf-8")
    (rep / "report.html").write_text("<html>ok</html>", encoding="utf-8")
    fig_dir = diff / "figures"
    fig_dir.mkdir()
    (fig_dir / "volcano.png").write_bytes(b"png")
    (fig_dir / "volcano.pdf").write_bytes(b"pdf")
    manifest = [
        {
            "id": "volcano_g1",
            "file_png": "volcano.png",
            "file_pdf": "volcano.pdf",
            "title": "差异火山图",
            "caption_zh": "展示差异表达基因的效应量与显著性。",
            "how_to_read_zh": "横轴 log2FC，纵轴 -log10 padj。",
            "n": 24,
            "test": "DESeq2 Wald",
        }
    ]
    (fig_dir / "figures_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
    )
    levels = {
        (sup.name if new_skeleton else "0.SupFile"): {
            "files": [{"path": "inputs.txt", "bytes": 2}]
        },
        (qc.name if new_skeleton else "1.QC"): {"files": [{"path": "qc.tsv", "bytes": 20}]},
        (diff.name if new_skeleton else "4.Differential"): {
            "files": [],
            "contrasts": [
                {
                    "id": "g_Control_vs_Treat",
                    "target": "Treat",
                    "reference": "Control",
                    "n_significant": 6,
                }
            ],
        },
        (rep.name if new_skeleton else "6.Report"): {"files": []},
    }
    if new_skeleton:
        levels["98.SupFile"] = levels.pop("98.SupFile")
    delivery = {
        "project": "bulk-rnaseq",
        "omicsflow_version": "0.9.0",
        "levels": levels,
        "files": {},
    }
    (pkg / "delivery.json").write_text(json.dumps(delivery, ensure_ascii=False), encoding="utf-8")
    (pkg / "report.html").write_text("<html>report</html>", encoding="utf-8")
    (pkg / "module_card.json").write_text(
        json.dumps({"id": "bulk_rnaseq", "title": "RNA-seq"}, ensure_ascii=False), encoding="utf-8"
    )
    (pkg / "validation_report.json").write_text(
        json.dumps(
            {"status": "PASS", "checks": [{"id": "figures", "status": "PASS"}]}, ensure_ascii=False
        ),
        encoding="utf-8",
    )
    return pkg


def test_canonical_level_aliases():
    assert canonical_level("02.QC") == "qc"
    assert canonical_level("1.QC") == "qc"
    assert canonical_level("98.SupFile") == "sup"
    assert canonical_level("0.SupFile") == "sup"
    assert canonical_level("99.Report") == "report"
    assert canonical_level("4.Differential") == "differential"
    assert canonical_level("unknown") is None


def test_inspect_new_skeleton_reads_delivery_and_manifest(tmp_path):
    pkg = _write_package(tmp_path, new_skeleton=True)
    info = inspect_package(pkg)
    assert info["new_skeleton"] is True
    assert info["delivery_present"] is True
    assert info["delivery_version"] == "0.9.0"
    assert [lv["canonical"] for lv in info["levels"]] == ["sup", "qc", "differential", "report"]
    assert all(lv["dir_exists"] for lv in info["levels"])
    assert info["figure_count"] == 1
    fig = info["figures"][0]
    assert fig["title"] == "差异火山图"
    assert "log2FC" in fig["caption_zh"] + fig["how_to_read_zh"]
    assert fig["png_exists"] is True
    assert Path(fig["file_png"]).name == "volcano.png"
    assert info["contrasts"][0]["id"] == "g_Control_vs_Treat"
    assert info["validation"]["status"] == "PASS"
    assert info["report_path"].endswith("report.html")


def test_inspect_legacy_skeleton_alias_and_dedupe(tmp_path):
    pkg = _write_package(tmp_path, new_skeleton=False)
    # 根 figures_manifest 与 4.Differential/figures 重复时只保留一份
    root_manifest = pkg / "figures_manifest.json"
    root_manifest.write_text(
        json.dumps(
            [{"id": "root_copy", "file_png": "4.Differential/figures/volcano.png", "title": "副本"}]
        ),
        encoding="utf-8",
    )
    info = inspect_package(pkg)
    assert info["new_skeleton"] is False
    assert info["levels"][0]["dir"] == "0.SupFile"
    assert info["figure_count"] == 1
    assert read_figures(pkg)[0]["title"] == "差异火山图"


def test_inspect_rejects_missing_dir(tmp_path):
    with pytest.raises(DeliveryContractError, match="交付目录不存在"):
        inspect_package(tmp_path / "nope")


def _fake_bin(tmp_path: Path, modality: str) -> Path:
    script = tmp_path / "fake_omicsflow"
    script.write_text(
        f"""#!/bin/sh
set -e
echo "$@" > "{tmp_path}/args.txt"
out=""
prev=""
for a in "$@"; do
  if [ "$prev" = "--out" ]; then out="$a"; fi
  prev="$a"
done
mkdir -p "$out/figures"
printf 'x\\n' > "$out/summary.json"
printf '<html>ok</html>' > "$out/report.html"
printf 'png' > "$out/umap.png"
printf 'png' > "$out/spatial.png"
if [ "{modality}" = "scrna" ]; then
  printf '%s' '[{{"id":"umap_clusters","file_png":"umap.png","title":"UMAP 聚类","caption_zh":"降维展示","how_to_read_zh":"每个点一个细胞","n":10,"test":"none"}}]' > "$out/figures/figures_manifest.json"
  printf '%s' '{{"id":"scrna","title":"单细胞"}}' > "$out/module_card.json"
else
  printf '%s' '[{{"id":"spatial_clusters","file_png":"spatial.png","title":"空间聚类","caption_zh":"组织切片","how_to_read_zh":"每个点一个 spot","n":10,"test":"Moran"}}]' > "$out/figures/figures_manifest.json"
  printf '%s' '{{"id":"spatial","title":"空间转录组"}}' > "$out/module_card.json"
fi
printf '%s' '{{"status":"PASS","checks":[{{"id":"figures","status":"PASS"}}]}}' > "$out/validation_report.json"
""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    return script


def test_run_scrna_adapter_with_fake_executable(tmp_path, monkeypatch):
    fake = _fake_bin(tmp_path, "scrna")
    inp = tmp_path / "input"
    inp.mkdir()
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SCRNPCMD", "")
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SCRNA_CMD", f"{fake} scrna")
    out = tmp_path / "out"
    result = run_modality("scrna", input_path=inp, out_dir=out, group_column="group", name="pbmc3k")
    args = (tmp_path / "args.txt").read_text(encoding="utf-8")
    assert f"--input {inp}" in args and f"--out {out}" in args
    assert "--group-column group" in args and "--name pbmc3k" in args
    assert result["modality"] == "scrna"
    assert result["figure_count"] == 1
    fig = result["figures"][0]
    assert fig["title"] == "UMAP 聚类"
    assert "每个点一个细胞" in fig["how_to_read_zh"]
    assert result["validation"]["status"] == "PASS"


def test_run_spatial_adapter_args_and_error(tmp_path, monkeypatch):
    fake = _fake_bin(tmp_path, "spatial")
    inp = tmp_path / "visium"
    inp.mkdir()
    monkeypatch.setenv("PROVENIO_OMICSFLOW_SPATIAL_CMD", f"{fake} spatial")
    result = run_modality(
        "spatial", input_path=inp, out_dir=tmp_path / "out", group_column="region"
    )
    assert result["modality"] == "spatial"
    assert result["figures"][0]["id"] == "spatial_clusters"
    with pytest.raises(ModalityError, match="输出目录非空"):
        run_modality("spatial", input_path=inp, out_dir=tmp_path / "out")
    with pytest.raises(ModalityError, match="输入不存在"):
        run_modality("scrna", input_path=tmp_path / "missing", out_dir=tmp_path / "out2")
    with pytest.raises(ModalityError, match="未知组学模态"):
        build_args("unknown", input_path=str(inp), out_dir=str(tmp_path / "o"))


def test_probe_modalities_lists_five(monkeypatch, tmp_path):
    fake = _fake_bin(tmp_path, "scrna")
    monkeypatch.setenv("OMICSFLOW_BIN", str(fake))
    rows = probe_modalities()
    assert [r["id"] for r in rows] == [
        "bulk_rnaseq",
        "microbiome_16s",
        "metabolomics",
        "scrna",
        "spatial",
    ]
    assert all(r["available"] for r in rows)
    assert rows[3]["command"].endswith("scrna")


def _exe(path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_omicsflow_probe_order_shared_across_adapters(monkeypatch, tmp_path):
    from provenio.adapters import omicsflow

    env_bin = _exe(tmp_path / "env_omicsflow")
    repo = tmp_path / "repo"
    repo_bin = _exe(repo / ".venv" / "bin" / "omicsflow")
    repo_python = _exe(repo / ".venv" / "bin" / "python")
    path_bin = _exe(tmp_path / "path_omicsflow")

    monkeypatch.setenv("OMICSFLOW_BIN", str(env_bin))
    monkeypatch.setenv("OMICSFLOW_REPO", str(repo))
    monkeypatch.setattr(
        omicsflow.shutil, "which", lambda name: str(path_bin) if name == "omicsflow" else None
    )

    candidates = omicsflow.candidate_executables()
    assert candidates[0] == [str(env_bin)]
    assert [str(repo_bin)] in candidates
    assert [str(repo_python), "-m", "omicsflow"] in candidates
    assert candidates.index([str(repo_bin)]) < candidates.index([str(path_bin)])
    assert omicsflow.find_executable() == [str(env_bin)]
    # 组学模态与 differential 适配器取同一首个候选
    assert resolve_command("bulk_rnaseq")[0] == [str(env_bin), "differential"]
    assert resolve_command("scrna")[0] == [str(env_bin), "scrna"]


def test_omicsflow_probe_falls_back_repo_venv_python_then_path(monkeypatch, tmp_path):
    from provenio.adapters import omicsflow

    repo = tmp_path / "repo"
    repo_bin = _exe(repo / ".venv" / "bin" / "omicsflow")
    repo_python = _exe(repo / ".venv" / "bin" / "python")
    path_bin = _exe(tmp_path / "path_omicsflow")

    monkeypatch.delenv("OMICSFLOW_BIN", raising=False)
    monkeypatch.setenv("OMICSFLOW_REPO", str(repo))
    monkeypatch.setattr(omicsflow, "candidate_repos", lambda: [repo])
    monkeypatch.setattr(
        omicsflow.shutil, "which", lambda name: str(path_bin) if name == "omicsflow" else None
    )

    assert omicsflow.find_executable() == [str(repo_bin)]
    assert resolve_command("spatial")[0] == [str(repo_bin), "spatial"]

    repo_bin.unlink()
    assert omicsflow.find_executable() == [str(repo_python), "-m", "omicsflow"]
    assert resolve_command("microbiome_16s")[0] == [
        str(repo_python),
        "-m",
        "omicsflow",
        "amplicon",
    ]

    repo_python.unlink()
    assert omicsflow.find_executable() == [str(path_bin)]
    assert resolve_command("metabolomics")[0] == [str(path_bin), "metabolomics"]

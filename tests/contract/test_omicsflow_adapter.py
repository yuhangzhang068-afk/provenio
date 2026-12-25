"""W2 契约测试：Studio 的 OmicsFlow 适配器与真实 OmicsFlow 命令行之间的契约。

需要本机有 OmicsFlow（环境变量 OMICSFLOW_BIN，或仓库旁的 ../omicsflow/.venv/bin/omicsflow）；
找不到时跳过。
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from provenio.adapters import omicsflow

HAS_OMICSFLOW = omicsflow.find_executable() is not None


@pytest.mark.contract
@pytest.mark.skipif(
    not HAS_OMICSFLOW, reason="需要本机 OmicsFlow（设置 OMICSFLOW_BIN 或保留 ../omicsflow）"
)
def test_real_omicsflow_differential_contract(tmp_path: Path) -> None:
    rng = np.random.default_rng(11)
    genes, samples = 200, 6
    names = ["C1", "C2", "C3", "T1", "T2", "T3"]
    counts = rng.negative_binomial(5, 0.008, size=(genes, samples)) + 5
    de_idx = rng.choice(genes, 16, replace=False)
    counts[de_idx[:8], 3:] = (counts[de_idx[:8], 3:] * rng.uniform(4, 9, (8, 1))).astype(int)
    counts[de_idx[8:], 3:] = (counts[de_idx[8:], 3:] * rng.uniform(0.05, 0.2, (8, 1))).astype(int)
    frame = pd.DataFrame(counts, columns=names)
    frame.insert(0, "gene_name", frame.index.map(lambda i: f"G{i:04d}"))
    frame.insert(0, "gene_id", frame.index.map(lambda i: f"G{i:04d}"))
    counts_path = tmp_path / "counts.tsv"
    frame.to_csv(counts_path, sep="\t", index=False)

    observations = pd.DataFrame({"sample": names, "group": ["Control"] * 3 + ["Treat"] * 3})
    contrast = {
        "id": "group_Control_vs_Treat",
        "variable": "group",
        "reference": "Control",
        "target": "Treat",
    }
    info = omicsflow.run_differential(
        counts_path, observations, contrast, tmp_path / "out", alpha=0.1
    )
    result = pd.read_csv(info["result_file"], sep="\t")
    for column in ("gene_id", "log2FoldChange", "lfcSE", "stat", "pvalue", "padj"):
        assert column in result.columns
    assert len(result) == genes
    significant = result[result["padj"] < 0.1]
    # 人工放大的 16 个基因里，大部分应被检出且方向正确
    detected = set(significant["gene_id"]) & {f"G{i:04d}" for i in de_idx}
    assert len(detected) >= 8
    up = significant[significant["log2FoldChange"] > 0]
    assert len(up) > 0
    assert info["engine"]  # engine.json 已写出
    assert (tmp_path / "out" / "observations.tsv").is_file()
    assert (tmp_path / "out" / "contrasts.yaml").is_file()

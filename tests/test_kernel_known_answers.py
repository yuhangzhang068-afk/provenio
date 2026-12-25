"""用已知答案检验内核：不依赖任何真实数据。"""

import shutil

import numpy as np
import pandas as pd
import pytest

from trustchain.kernel import run_arbiter

pytestmark = pytest.mark.skipif(shutil.which("Rscript") is None, reason="需要安装 R")


def _data(n_clusters_per_arm: int, per_cluster: int = 4, effect: float = 0.0, seed: int = 1):
    rng = np.random.default_rng(seed)
    rows = []
    for arm in (0, 1):
        for c in range(n_clusters_per_arm):
            u = rng.normal(0, 0.5)
            for _ in range(per_cluster):
                rows.append(
                    {
                        "y": rng.normal(0, 1) + u + effect * arm,
                        "T": arm,
                        "Batch": "b1",
                        "Cage": f"{'AB'[arm]}{c}",
                    }
                )
    return pd.DataFrame(rows)


def test_wild_bootstrap_p_floor_is_two_over_two_to_the_g():
    """6 个簇（每组 3 个）时，符号全枚举 2^6 = 64 种，P 的下限是 2/64。"""
    out = run_arbiter(_data(3, effect=6.0))["methods"].set_index("model")
    assert out.loc["restricted_wild_CR1", "sign_patterns"] == 64
    assert out.loc["restricted_wild_CR1", "p"] >= 2 / 64 - 1e-12


def test_all_models_agree_in_direction_for_a_strong_effect():
    out = run_arbiter(_data(6, effect=3.0))["methods"]
    assert (out["beta"] > 0).all()
    assert (out["p"] < 0.05).all()


def test_null_effect_is_not_called_significant_by_cluster_aware_models():
    out = run_arbiter(_data(6, effect=0.0, seed=7))["methods"].set_index("model")
    assert out.loc["restricted_wild_CR1", "p"] > 0.05
    assert out.loc["CR1_within_batch_z", "p"] > 0.05


def test_missing_columns_are_reported():
    from trustchain.kernel import KernelError

    with pytest.raises(KernelError):
        run_arbiter(pd.DataFrame({"y": [1.0], "T": [1]}))

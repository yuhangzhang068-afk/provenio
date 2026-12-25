"""设计感知的模型仲裁：同一个检验，按设计并列给出各口径，并汇总一致性。"""

from __future__ import annotations

import hashlib
import platform
import sys
from dataclasses import dataclass

import numpy as np
import pandas as pd

from trustchain.design import Design
from trustchain.kernel import run_arbiter
from trustchain.ledger import Ledger


@dataclass
class Arbitration:
    hypothesis_id: str
    methods: pd.DataFrame  # 各口径：beta、se、lo、hi、p、df
    mixed_diagnostics: dict  # 混合模型：ICC、奇异、收敛
    concordance: dict  # 口径一致性汇总
    primary_model: str
    primary: dict  # 主口径的结果行
    versions: dict


def prepare(df: pd.DataFrame, design: Design) -> pd.DataFrame:
    """按设计取出两组、编码处理变量，并生成内核需要的列。"""
    c = design.comparison
    sub = df[df[c.treat_column].isin([c.treat_level, c.reference_level])].copy()
    out = pd.DataFrame(
        {
            "y": pd.to_numeric(sub[design.outcome_column], errors="coerce"),
            "T": (sub[c.treat_column] == c.treat_level).astype(int),
            "Batch": sub[design.batch_column].astype(str) if design.batch_column else "all",
            "Cage": sub[design.cluster_column].astype(str),
        }
    )
    return out.dropna(subset=["y"]).reset_index(drop=True)


def _concordance(methods: pd.DataFrame, alpha: float = 0.05) -> dict:
    m = methods.dropna(subset=["p"])
    standardised = m[
        m["model"].isin(
            [
                "OLS_within_batch_z",
                "CR1_within_batch_z",
                "restricted_wild_CR1",
                "lmerTest_within_batch_z",
                "OLS_residual_SD",
            ]
        )
    ]
    signs = np.sign(m["beta"].to_numpy())
    return {
        "n_models": int(len(m)),
        "direction_agree": bool(len(set(signs[signs != 0])) <= 1),
        "p_min": float(m["p"].min()),
        "p_max": float(m["p"].max()),
        "n_p_below_alpha": int((m["p"] < alpha).sum()),
        "all_below_alpha": bool((m["p"] < alpha).all()),
        "none_below_alpha": bool((m["p"] >= alpha).all()),
        "crosses_alpha": bool(((m["p"] < alpha).any()) and ((m["p"] >= alpha).any())),
        "standardised_p_range": [float(standardised["p"].min()), float(standardised["p"].max())]
        if len(standardised)
        else None,
    }


def arbitrate(
    df: pd.DataFrame,
    design: Design,
    *,
    hypothesis_id: str,
    ledger: Ledger | None = None,
    wild_interval: bool = False,
    dataset_fingerprint: str | None = None,
) -> Arbitration:
    d = prepare(df, design)
    res = run_arbiter(d, wild_interval=wild_interval)
    methods: pd.DataFrame = res["methods"]
    if design.primary_model not in set(methods["model"]):
        raise ValueError(f"主口径 {design.primary_model} 不在可用口径里：{list(methods['model'])}")
    primary = methods[methods["model"] == design.primary_model].iloc[0].to_dict()
    mixed = res["mixed"].iloc[0].to_dict() if len(res["mixed"]) else {}
    arb = Arbitration(
        hypothesis_id=hypothesis_id,
        methods=methods,
        mixed_diagnostics=mixed,
        concordance=_concordance(methods),
        primary_model=design.primary_model,
        primary=primary,
        versions={
            **res["versions"],
            "python": sys.version.split()[0],
            "platform": platform.platform(),
        },
    )
    if ledger is not None:
        preset = ledger.is_preregistered(hypothesis_id)
        ledger.append(
            "arbitrate",
            {
                "hypothesis_id": hypothesis_id,
                "status": "preset" if preset else "exploratory",
                "design": design.model_dump(),
                "dataset_sha256": dataset_fingerprint
                or hashlib.sha256(d.to_csv(index=False).encode("utf-8")).hexdigest(),
                "n": int(len(d)),
                "n_clusters": int(d["Cage"].nunique()),
                "models": [
                    {
                        k: (None if (isinstance(v, float) and np.isnan(v)) else v)
                        for k, v in r.items()
                    }
                    for r in methods.to_dict("records")
                ],
                "concordance": arb.concordance,
                "versions": arb.versions,
            },
        )
    return arb

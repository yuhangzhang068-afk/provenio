"""命令行：trustchain arbitrate / ledger-verify / ledger-counts。"""

from __future__ import annotations

import argparse
import sys

import pandas as pd

from trustchain.arbiter import arbitrate
from trustchain.design import Comparison, Design
from trustchain.ledger import Ledger


def cmd_arbitrate(a: argparse.Namespace) -> int:
    df = pd.read_csv(a.data, encoding="utf-8-sig")
    design = Design(
        outcome_column=a.outcome,
        cluster_column=a.cluster,
        batch_column=a.batch,
        comparison=Comparison(
            treat_column=a.group, treat_level=a.treat, reference_level=a.reference
        ),
        primary_model=a.primary,
    )
    ledger = Ledger(a.ledger) if a.ledger else None
    arb = arbitrate(df, design, hypothesis_id=a.hypothesis or a.outcome, ledger=ledger)
    pd.set_option("display.width", 200)
    print(
        arb.methods[["model", "beta", "lo", "hi", "p", "df"]].to_string(
            index=False, float_format=lambda x: f"{x:.5g}"
        )
    )
    c = arb.concordance
    print(
        f"\n口径数 {c['n_models']}；方向一致：{c['direction_agree']}；"
        f"P 范围 {c['p_min']:.4g} 至 {c['p_max']:.4g}；"
        f"P < 0.05 的口径 {c['n_p_below_alpha']}/{c['n_models']}；"
        f"主口径 {arb.primary_model}：P = {arb.primary['p']:.4g}"
    )
    return 0


def cmd_verify(a: argparse.Namespace) -> int:
    ok, bad = Ledger(a.ledger).verify()
    print("账本完好" if ok else f"账本在事件 {bad} 处被破坏")
    return 0 if ok else 1


def cmd_counts(a: argparse.Namespace) -> int:
    print(Ledger(a.ledger).test_counts())
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="trustchain")
    s = p.add_subparsers(dest="cmd", required=True)
    pa = s.add_parser("arbitrate", help="对一个终点并列运行各统计口径")
    pa.add_argument("--data", required=True)
    pa.add_argument("--outcome", required=True)
    pa.add_argument("--group", required=True)
    pa.add_argument("--treat", required=True)
    pa.add_argument("--reference", required=True)
    pa.add_argument("--cluster", required=True)
    pa.add_argument("--batch")
    pa.add_argument("--ledger")
    pa.add_argument("--hypothesis")
    pa.add_argument("--primary", default="CR1_within_batch_z")
    pa.set_defaults(func=cmd_arbitrate)
    pv = s.add_parser("ledger-verify")
    pv.add_argument("--ledger", required=True)
    pv.set_defaults(func=cmd_verify)
    pc = s.add_parser("ledger-counts")
    pc.add_argument("--ledger", required=True)
    pc.set_defaults(func=cmd_counts)
    a = p.parse_args(argv)
    return a.func(a)


if __name__ == "__main__":
    sys.exit(main())

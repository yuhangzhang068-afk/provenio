"""统计内核调用：Python 把数据写成 CSV，Rscript 计算，结果以 JSON 返回。

不嵌入 R（不用 rpy2）：进程隔离更稳，R 的版本与库也可以独立固定。
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
R_DIR = ROOT / "r"
DEFAULT_RLIB = ROOT / ".rlib"


class KernelError(RuntimeError):
    pass


def run_arbiter(
    data: pd.DataFrame,
    *,
    wild_interval: bool = False,
    max_enum: int = 14,
    rlib: Path | None = None,
    timeout: int = 600,
) -> dict:
    """data 须含列 y、T、Batch、Cage。

    返回 {'methods': DataFrame, 'mixed': DataFrame, 'versions': dict}。
    """
    need = {"y", "T", "Batch", "Cage"}
    if not need <= set(data.columns):
        raise KernelError(f"缺少列：{sorted(need - set(data.columns))}")
    with tempfile.TemporaryDirectory(prefix="trustchain-") as tmp:
        tmp = Path(tmp)
        data.to_csv(tmp / "in.csv", index=False, encoding="utf-8")
        (tmp / "params.json").write_text(
            json.dumps({"wild_interval": wild_interval, "max_enum": max_enum}), encoding="utf-8"
        )
        env = dict(os.environ)
        lib = rlib or DEFAULT_RLIB
        if lib and Path(lib).exists():
            env["TRUSTCHAIN_RLIB"] = str(lib)
        proc = subprocess.run(
            [
                "Rscript",
                str(R_DIR / "run_arbiter.R"),
                str(tmp / "in.csv"),
                str(tmp / "params.json"),
                str(tmp / "out.json"),
            ],
            capture_output=True,
            text=True,
            env=env,
            timeout=timeout,
        )
        if proc.returncode != 0:
            raise KernelError(f"R 内核失败：\n{proc.stderr[-1500:]}")
        out = json.loads((tmp / "out.json").read_text(encoding="utf-8"))
    return {
        "methods": pd.DataFrame(out["methods"]),
        "mixed": pd.DataFrame(out["mixed"]),
        "versions": out["versions"],
    }

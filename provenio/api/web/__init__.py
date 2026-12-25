"""本地网页的 REST 层（波次 B · B3）。

接口按 `docs/ARCHITECTURE.md` 的 5 个核心任务组织；所有指标都来自真实档案库，
没有任何占位数字。
"""

from __future__ import annotations

from provenio.api.web.app import create_app

__all__ = ["create_app"]

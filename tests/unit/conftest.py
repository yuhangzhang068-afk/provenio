"""单元测试不加载外接盘上的重排模型。"""

import pytest


@pytest.fixture(autouse=True)
def _no_rerank_model(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROVENIO_RERANK_DIR", "")

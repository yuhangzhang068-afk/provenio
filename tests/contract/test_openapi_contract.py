"""B3 契约测试：REST 接口契约与前端类型必须同步。

- `docs/openapi.json` 必须与后端实际暴露的 OpenAPI 文档一致（改了接口就要重新生成）。
- `web/src/api/schema.ts` 必须覆盖每一个接口路径。
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from provenio.api.web.app import create_app

ROOT = Path(__file__).resolve().parents[2]
OPENAPI_PATH = ROOT / "docs" / "openapi.json"
SCHEMA_PATH = ROOT / "web" / "src" / "api" / "schema.ts"


@pytest.fixture(scope="module")
def schema() -> dict:
    return create_app(ROOT / "registry.db").openapi()


@pytest.mark.contract
def test_committed_openapi_matches_backend(schema: dict) -> None:
    assert OPENAPI_PATH.is_file(), "缺少 docs/openapi.json，请运行 npm run types 的生成步骤"
    committed = json.loads(OPENAPI_PATH.read_text(encoding="utf-8"))
    assert committed["paths"].keys() == schema["paths"].keys()
    assert committed["components"]["schemas"].keys() == schema["components"]["schemas"].keys()


@pytest.mark.contract
def test_frontend_types_cover_every_endpoint(schema: dict) -> None:
    assert SCHEMA_PATH.is_file(), "缺少 web/src/api/schema.ts"
    text = SCHEMA_PATH.read_text(encoding="utf-8")
    missing = [path for path in schema["paths"] if f'"{path}"' not in text]
    assert not missing, f"前端类型缺少这些接口：{missing}"


@pytest.mark.contract
def test_every_job_endpoint_is_documented(schema: dict) -> None:
    paths = set(schema["paths"])
    for required in (
        "/api/jobs",
        "/api/search",
        "/api/cards",
        "/api/numbers",
        "/api/families",
        "/api/orphans",
        "/api/stale",
        "/api/consistency",
        "/api/delivery",
        "/api/binding/preview",
        "/api/provenance/{card_id}",
        "/api/scan/incremental",
    ):
        assert required in paths, required

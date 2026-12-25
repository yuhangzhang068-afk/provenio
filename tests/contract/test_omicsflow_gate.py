"""S3-W11 契约测试：真实 OmicsFlow gate 探测（占位分支）。"""

from __future__ import annotations

import json

import pytest

from provenio.adapters import omicsflow_gate


@pytest.mark.contract
def test_gate_catalog_matches_real_omicsflow_state_without_leaking_paths() -> None:
    if not omicsflow_gate.candidate_repos():
        pytest.skip("没有候选 OmicsFlow 仓库")
    catalog = omicsflow_gate.catalog()
    text = json.dumps(catalog, ensure_ascii=False)
    assert ("/Use" "rs/") not in text and "/home/" not in text
    if catalog["ready"]:
        assert catalog["source"] == "omicsflow_gate"
        items = catalog["items"]
        assert items and all(item["kind"] == "omicsflow_gate" for item in items)
    else:
        assert catalog["source"] == "synthetic_placeholder"
        assert catalog["placeholder"] is True
        assert "gate" in catalog["reason"]
        item = catalog["items"][0]
        assert item["placeholder"] is True and item["not_ready_reason"]

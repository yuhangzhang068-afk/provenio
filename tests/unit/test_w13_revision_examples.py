"""S3-W13 单元测试：图上圈选返修（指令解析/修订史/重绘）。"""

from __future__ import annotations

import base64
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api import figure_revision
from provenio.api.web.app import create_app


def _client(tmp_path: Path) -> TestClient:
    return TestClient(create_app(tmp_path / "demo.db", data_dir=tmp_path / "data"))


def _make_chart(client: TestClient) -> int:
    csv = b"group,weight_g\nControl,21.2\nControl,22.4\nTreat,26.1\nTreat,27.3\n"
    ds = client.post(
        "/api/datasets",
        json={
            "filename": "grouped.csv",
            "content_base64": base64.b64encode(csv).decode("ascii"),
            "name": "合成分组表",
        },
    )
    assert ds.status_code == 200, ds.text
    created = client.post(
        "/api/figures",
        json={
            "title": "分组比较",
            "source": "chart",
            "dataset_id": ds.json()["id"],
            "spec": {"chart": "box", "x": "group", "y": ["weight_g"]},
            "style": "paper",
        },
    )
    assert created.status_code == 200, created.text
    return int(created.json()["id"])


@pytest.mark.unit
def test_parse_instruction_supported_commands() -> None:
    spec = {"chart": "box", "x": "group", "y": ["weight_g"], "palette": "default"}
    changes, title, new_spec, notes = figure_revision.parse_instruction(
        "标题改成 体重比较，配色改成色盲友好，字号放大 1.2 倍，图宽改为 120 mm，"
        "标注样本量，标注统计方法：Welch t 检验",
        spec,
        "旧标题",
    )
    assert title == "体重比较"
    assert new_spec["palette"] == "okabe_ito"
    assert new_spec["font_scale"] == 1.25 or new_spec["font_scale"] == 1.2
    assert new_spec["width_mm"] == 120.0
    assert new_spec["show_n"] is True
    assert new_spec["stats_note"] == "Welch t 检验"
    assert changes["title"] == {"before": "旧标题", "after": "体重比较"}
    assert len(notes) >= 5


@pytest.mark.unit
def test_parse_instruction_rejects_unclear_and_out_of_range() -> None:
    spec = {"chart": "box", "x": "group", "y": ["weight_g"]}
    with pytest.raises(figure_revision.RevisionError):
        figure_revision.parse_instruction("随便好看一点", spec, "标题")
    with pytest.raises(figure_revision.RevisionError):
        figure_revision.parse_instruction("图宽改为 900 mm", spec, "标题")


@pytest.mark.unit
def test_normalize_selection_clamps_and_rejects_tiny_box() -> None:
    assert figure_revision.normalize_selection({"x0": 80, "y0": 70, "x1": 10, "y1": 20}) == {
        "x0": 10.0,
        "y0": 20.0,
        "x1": 80.0,
        "y1": 70.0,
    }
    with pytest.raises(figure_revision.RevisionError):
        figure_revision.normalize_selection({"x0": 10, "y0": 10, "x1": 10.1, "y1": 10.1})
    assert figure_revision.normalize_selection(None) is None


@pytest.mark.unit
def test_figure_revise_records_history_and_updates_figure(tmp_path: Path) -> None:
    client = _client(tmp_path)
    figure_id = _make_chart(client)
    response = client.post(
        f"/api/figures/{figure_id}/revise",
        json={
            "instruction": "标题改成 体重与血糖，配色改成色盲友好，标注样本量",
            "selection": {"x0": 10, "y0": 10, "x1": 45, "y1": 35},
        },
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["revision_count"] == 1
    assert body["figure"]["title"] == "体重与血糖"
    assert body["figure"]["revision_count"] == 1
    assert body["figure"]["spec"]["palette"] == "okabe_ito"
    assert body["figure"]["spec"]["show_n"] is True
    assert body["revision"]["selection"] == {"x0": 10.0, "y0": 10.0, "x1": 45.0, "y1": 35.0}
    history = client.get(f"/api/figures/{figure_id}/revisions").json()
    assert history["count"] == 1
    assert history["items"][0]["instruction"].startswith("标题改成")
    render = client.get(f"/api/figures/{figure_id}/render?format=svg")
    assert render.status_code == 200
    assert render.content.startswith(b"<?xml")
    assert len(render.content) > 1000


@pytest.mark.unit
def test_revise_rejects_bad_instruction_and_unknown_figure(tmp_path: Path) -> None:
    client = _client(tmp_path)
    figure_id = _make_chart(client)
    bad = client.post(f"/api/figures/{figure_id}/revise", json={"instruction": "随便改"})
    assert bad.status_code == 400
    assert "没有识别到可执行的修改" in bad.json()["detail"]
    missing = client.post("/api/figures/9999/revise", json={"instruction": "标注样本量"})
    assert missing.status_code == 400
    assert client.get("/api/figures/9999/revisions").status_code == 404


@pytest.mark.unit
def test_run_source_figure_has_chinese_revise_hint(tmp_path: Path) -> None:
    client = _client(tmp_path)
    assert client.get("/api/health").status_code == 200
    conn = sqlite3.connect(tmp_path / "demo.db")
    conn.execute(
        "INSERT INTO figures(title, source, spec_json, style, created_at) "
        "VALUES ('运行图', 'run', '{}', 'paper', '2026-12-16T00:00:00Z')"
    )
    conn.commit()
    conn.close()
    response = client.post("/api/figures/1/revise", json={"instruction": "标注样本量"})
    assert response.status_code == 400
    assert "暂不支持图上返修" in response.json()["detail"]

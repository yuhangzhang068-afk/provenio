"""V10 个人偏好档案：注入点前后对比、分层优先级、硬规则违规用例、版本历史。合成数据。"""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from provenio.api import embeddings, home_ops, profile_ops, qa_ops, rerank
from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db


@pytest.fixture(autouse=True)
def _fake_vectors(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake(texts, *, kind="passage"):
        return [bytes(embeddings.EMBEDDING_DIM * 4) for _ in texts]

    monkeypatch.setattr(embeddings, "encode_texts", fake)


def _values(data: Path, **sections) -> dict:
    profile_ops.save(data, sections)
    return profile_ops.resolve(data)["values"]


def _library(tmp_path: Path):
    folder = tmp_path / "课题甲"
    (folder / "草稿").mkdir(parents=True)
    for name in ("a.csv", "b.csv", "草稿/c.csv"):
        (folder / name).write_text("col\n1\n", encoding="utf-8")
    return folder, init_db(tmp_path / "home.db")


# —— 注入点：改参数 → 行为变化 ——


def test_inject_analysis_defaults(tmp_path: Path) -> None:
    before = profile_ops.resolve(tmp_path)["values"]
    assert profile_ops.analysis_args(before, "microbiome_16s", []) == []
    after = _values(tmp_path, analysis={"alpha": 0.01, "permutations": 4999, "impute": "knn"})
    args = profile_ops.analysis_args(after, "microbiome_16s", [])
    assert args == ["--alpha", "0.01", "--permutations", "4999"]
    assert "--impute" in profile_ops.analysis_args(after, "metabolomics", [])
    assert profile_ops.analysis_args(after, "bulk_rnaseq", ["--alpha", "0.2"]) == ["--alpha", "0.2"]


def test_inject_answering_rules(tmp_path: Path, monkeypatch) -> None:
    folder, conn = _library(tmp_path)
    home_ops.add_paths(conn, [str(folder)])
    home_ops.index_pending(str(tmp_path / "home.db"))
    monkeypatch.setattr(rerank, "model_dir", lambda: tmp_path)
    monkeypatch.setattr(rerank, "_score", lambda _p, pairs: [0.5] * len(pairs))
    assert len(home_ops.search(conn, "问一句", _values(tmp_path))["results"]) == 3
    strict = _values(tmp_path, answering={"min_relevance": 0.9})
    assert home_ops.search(conn, "问一句", strict)["results"] == []
    short = _values(tmp_path, answering={"max_results": 1})
    assert len(home_ops.search(conn, "问一句", short)["results"]) == 1


def test_inject_report_wording(tmp_path: Path) -> None:
    run = {"params": {"modality": "metabolomics", "extra_args": ["--alpha", "0.01"]}}
    plain = home_ops._paragraph(run, _values(tmp_path))
    assert "α = 0.01" in plain and "尚未核实" in plain
    changed = _values(tmp_path, wording={"note_unverified": False, "closing_sentence": "见附表。"})
    text = home_ops._paragraph(run, changed)
    assert "尚未核实" not in text and text.endswith("见附表。")


def test_inject_scanning_rules(tmp_path: Path) -> None:
    folder, conn = _library(tmp_path)
    rules = _values(tmp_path, scanning={"skip_dirs": ["草稿"], "project_names": {"课题甲": "甲"}})
    assert home_ops.add_paths(conn, [str(folder)], rules)["added"] == 2
    assert {i["project"] for i in home_ops.list_items(conn)["items"]} == {"甲"}


def test_inject_boundary_blocks_export_over_api(tmp_path: Path) -> None:
    folder, conn = _library(tmp_path)
    conn.close()
    client = TestClient(create_app(tmp_path / "home.db", data_dir=tmp_path / "data"))
    client.post("/api/home/add", json={"paths": [str(folder)]}).raise_for_status()
    url, params = "/api/home/export/project", {"name": "课题甲"}
    pack = client.get(url, params=params)
    manifest = json.loads(zipfile.ZipFile(io.BytesIO(pack.content)).read("manifest.json"))
    assert len(manifest["profile_hash"]) == 64
    body = {"profile": {"boundary": {"protected_paths": [str(folder)]}}}
    assert client.put("/api/home/profile", json=body).status_code == 200  # 改完即生效
    blocked = client.get(url, params=params)
    assert blocked.status_code == 400 and "受保护" in blocked.json()["detail"]


# —— 分层 ——


def test_layers_and_sources(tmp_path: Path) -> None:
    profile_ops.save(
        tmp_path,
        {
            "analysis": {"alpha": 0.05},
            "boundary": {"protected_paths": ["/a"]},
            "projects": {"甲": {"analysis": {"alpha": 0.01}, "boundary": {"protected_paths": []}}}},
    )  # fmt: skip
    assert profile_ops.resolve(tmp_path)["values"]["analysis"]["alpha"] == 0.05  # 作者盖默认
    project = profile_ops.resolve(tmp_path, "甲")
    assert project["values"]["analysis"]["alpha"] == 0.01  # 课题盖作者
    assert project["sources"]["analysis.alpha"] == "课题 甲"
    assert project["values"]["boundary"]["protected_paths"] == ["/a"]  # 硬规则放松不了
    run = profile_ops.resolve(tmp_path, "甲", {"analysis": {"alpha": 0.2}})
    assert run["values"]["analysis"]["alpha"] == 0.2 and run["sources"]["analysis.alpha"] == "本次"
    again = profile_ops.resolve(tmp_path, "甲", {"analysis": {"alpha": 0.2}})
    assert run["hash"] == again["hash"] != project["hash"]


# —— 硬规则违规用例 ——

PROTECTED_TRIES = [
    "{root}",
    "{root}/x.csv",
    "{root}/深/层/x.csv",
    "{root}/../{name}/x.csv",
    "{root}//x.csv",
    "{root}/./x.csv",
    "{upper}/x.csv",
    "{link}/x.csv",
]


@pytest.mark.parametrize("template", PROTECTED_TRIES)
def test_violation_protected_path(tmp_path: Path, template: str) -> None:
    root = tmp_path / "secret"
    root.mkdir()
    (tmp_path / "shortcut").symlink_to(root)
    values = _values(tmp_path / "data", boundary={"protected_paths": [str(root)]})
    path = template.format(
        root=root, name=root.name, upper=str(root).upper(), link=tmp_path / "shortcut"
    )
    with pytest.raises(profile_ops.ProfileError):
        profile_ops.require_exportable(values, [path])
    assert not profile_ops.is_protected(values, tmp_path / "secret_not_really")


@pytest.mark.parametrize("mode", ["local_llm", "deployer_api"])
@pytest.mark.parametrize("layer", ["作者", "课题", "本次"])
def test_violation_disabled_channel(tmp_path: Path, mode: str, layer: str) -> None:
    ban = {"boundary": {"disabled_channels": ["c1", "c2"]}}
    profile_ops.save(tmp_path, ban if layer == "作者" else {"projects": {"甲": ban}})
    run = ban if layer == "本次" else None
    values = profile_ops.resolve(tmp_path, "甲" if layer == "课题" else "", run)["values"]
    conn = init_db(tmp_path / "home.db")
    with pytest.raises(profile_ops.ProfileError):
        qa_ops.ask(conn, "问题", mode=mode, values=values)


@pytest.mark.parametrize("phrase", ["证明了", "首次发现", "显著改善", "毫无疑问", "彻底", "完全"])
def test_violation_forbidden_phrase(tmp_path: Path, phrase: str) -> None:
    values = _values(
        tmp_path, wording={"forbidden_phrases": [phrase], "closing_sentence": f"本研究{phrase}。"}
    )
    text, reason = home_ops._checked_paragraph({"params": {"modality": "metabolomics"}}, values)
    assert text == "" and phrase in reason


@pytest.mark.parametrize(
    "bad",
    [
        {"analysis": {"alpha": 2}},
        {"analysis": {"impute": "mean"}},
        {"boundary": {"disabled_channels": ["c0"]}},
        {"boundary": {"protected": []}},
        {"nothing": {}},
        {"projects": {"甲": {"analysis": {"alpha": -1}}}},
        {"projects": {"甲": {"analysis": {"beta": 1}}}},
    ],
)
def test_invalid_profile_is_rejected_and_not_saved(tmp_path: Path, bad: dict) -> None:
    with pytest.raises(profile_ops.ProfileError):
        profile_ops.save(tmp_path, bad)
    assert profile_ops.versions(tmp_path) == []


def test_history_diff_rollback_and_raw_file_edit(tmp_path: Path) -> None:
    for i in range(55):
        profile_ops.save(tmp_path, {"analysis": {"seed": i}})
    assert len(profile_ops.versions(tmp_path)) == 55
    assert '-    "seed": 0' in profile_ops.diff(tmp_path, 1, 2)
    assert profile_ops.rollback(tmp_path, 3)["version"] == 56
    assert profile_ops.load(tmp_path).analysis.seed == 2
    raw = tmp_path / "profile" / "profile.json"
    raw.write_text('{"analysis": {"seed": 99}}', encoding="utf-8")
    assert profile_ops.load(tmp_path).analysis.seed == 99  # 手改文件即时生效
    raw.write_text("{坏的", encoding="utf-8")
    with pytest.raises(profile_ops.ProfileError):
        profile_ops.load(tmp_path)


def test_qa_log_records_profile_snapshot(tmp_path):
    from provenio.api import profile_ops, qa_ops
    from provenio.registry.migrations import init_db

    conn = init_db(tmp_path / "q.db")
    values = profile_ops.resolve(tmp_path)["values"]
    qa_ops.ask(conn, "没有的东西", values=values)
    stored = conn.execute("SELECT profile_hash FROM qa_logs").fetchone()[0]
    assert stored == profile_ops.resolve(tmp_path)["hash"]

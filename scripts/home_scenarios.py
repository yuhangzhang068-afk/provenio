"""五件烦事的闭环自测（合成文件 + OmicsFlow 自带公开基准）。

每件都走“丢进来 → 找到 → 出结果 → 能溯源”，走真实接口、真实向量模型与真实分析命令。
“步数”按界面上使用者的操作次数计。
用法：home_scenarios.py [--keep DIR]（保留演示数据供截图）
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from provenio.adapters import omicsflow_modalities
from provenio.api import home_ops
from provenio.api.web.app import create_app


def make_files(root: Path) -> dict[str, Path]:
    """合成的课题文件夹；分析输入复制自公开基准包。"""
    from openpyxl import Workbook

    project = root / "示例课题"
    project.mkdir(parents=True)
    for name in ("growth_figure_v1.png", "growth_figure_v2.png"):
        shutil.copy(Path(__file__).parents[1] / "docs/design/fonts/home/study.jpg", project / name)
        time.sleep(0.02)
    book = Workbook()
    book.active.append(["sample_id", "body_weight_g", "open_field_time_s"])
    book.active.append(["S1", 21.4, 33.0])
    book.save(project / "growth_record.xlsx")
    bench = omicsflow_modalities.omicsflow_repo() / "benchmark_pack"
    out = {"project": project}
    for key, folder in (
        ("microbiome_16s", "amplicon_dietswap"),
        ("metabolomics", "metabolomics_nutrimouse"),
    ):
        out[key] = root / f"公开基准_{key}"
        shutil.copytree(bench / folder / "inputs", out[key])
    # RNA-seq 需要 counts / observations / contrasts 三件套，用 OmicsFlow 的金标夹具
    out["bulk_rnaseq"] = root / "公开基准_bulk_rnaseq"
    shutil.copytree(
        bench.parent / "tests/fixtures/golden/rnaseq",
        out["bulk_rnaseq"],
        ignore=shutil.ignore_patterns("expected.json"),
    )
    return out


def _sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Walk:
    """一件烦事：依次记录四个阶段的耗时，任一阶段断言失败即记下阶段名。"""

    def __init__(self, name: str, steps: int, report: list[dict]):
        self.row = {"scenario": name, "ok": False, "steps": steps, "stages": {}, "detail": ""}
        report.append(self.row)

    def __call__(self, stage: str, work_fn):
        started = time.monotonic()
        value = work_fn()
        self.row["stages"][stage] = round(time.monotonic() - started, 2)
        return value


class Home:
    def __init__(self, work: Path):
        self.db = str(work / "home.db")
        self.client = TestClient(create_app(work / "home.db", data_dir=work / "data"))

    def add(self, path: Path) -> None:
        self.client.post("/api/home/add", json={"paths": [str(path)]}).raise_for_status()
        home_ops.index_pending(self.db)

    def search(self, query: str) -> list[dict]:
        response = self.client.get("/api/home/search", params={"q": query})
        response.raise_for_status()
        return response.json()["results"]

    def analyse(self, modality: str, source: Path) -> dict:
        body = {"input_path": str(source)}
        profile = self.client.post("/api/omicsflow/profile", json=body).json()
        assert profile["ready"], profile["issues"]
        body = {"modality": modality, "input_path": str(source)}
        response = self.client.post("/api/omicsflow/run", json=body)
        assert response.status_code == 200, response.json().get("detail")
        entry = self.shelf()[0]
        assert entry["paragraph"] and (entry["figures"] or entry["tables"]), "没有图表或段落"
        return entry

    def shelf(self) -> list[dict]:
        return self.client.get("/api/home/results").json()["items"]

    def pack(self, url: str, **params) -> zipfile.ZipFile:
        """下载结果包或交接包，并逐个文件核对清单哈希。"""
        response = self.client.get(url, params=params)
        response.raise_for_status()
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        manifest = json.loads(archive.read("manifest.json"))
        for name, digest in manifest["files"].items():
            assert hashlib.sha256(archive.read(name)).hexdigest() == digest, name
        assert set(manifest["files"]) | {"manifest.json"} == set(archive.namelist())
        return archive


def p1_latest(walk: Walk, home: Home, files: dict) -> str:
    walk("丢进来", lambda: home.add(files["project"]))
    hits = walk("找到", lambda: home.search("growth_figure"))
    top = hits[0]["item"]
    assert top["name"] == "growth_figure_v2.png" and hits[0]["latest"] and hits[0]["versions"] == 2

    def open_latest() -> None:
        response = home.client.get(f"/api/home/items/{top['id']}/file")
        assert response.content == (files["project"] / "growth_figure_v2.png").read_bytes()

    walk("出结果", open_latest)

    def trace() -> None:
        assert top["path"] == str(files["project"] / "growth_figure_v2.png")
        assert top["mtime_ns"] == Path(top["path"]).stat().st_mtime_ns
        older = [h for h in hits if h["item"]["name"] == "growth_figure_v1.png"]
        assert older and not older[0]["latest"]

    walk("能溯源", trace)
    return "新版排首位，旧版有标注，可打开，路径与时间对得上"


def p2_provenance(walk: Walk, home: Home, files: dict) -> str:
    source = files["metabolomics"]
    walk("丢进来", lambda: home.add(source))
    assert walk("找到", lambda: home.search("metabolomics")), "按课题名找不到数据"
    entry = walk("出结果", lambda: home.analyse("metabolomics", source))

    def trace() -> None:
        assert entry["source"] == str(source) and entry["input_sha256"] and entry["created_at"]
        assert entry["params"]["command"] and not entry["stale"]
        assert home.client.get(entry["figures"][0]).status_code == 200
        with (source / "observations.tsv").open("a") as handle:
            handle.write("\n")
        assert home.shelf()[0]["stale"] == "来源改过了"

    walk("能溯源", trace)
    return "图带来源、参数、时间与指纹；来源改动后标出"


def p3_handover(walk: Walk, home: Home, files: dict) -> str:
    project = files["project"]
    walk("丢进来", lambda: home.add(project))
    hits = walk("找到", lambda: home.search("体重"))
    assert any(h["item"]["name"] == "growth_record.xlsx" for h in hits), "中文问不到英文列名"
    archive = walk("出结果", lambda: home.pack("/api/home/export/project", name=project.name))

    def trace() -> None:
        manifest = json.loads(archive.read("manifest.json"))
        assert len(manifest["origins"]) == 3
        for name, origin in manifest["origins"].items():
            assert manifest["files"][name] == _sha(origin)

    walk("能溯源", trace)
    return "按课题打包，清单里每个文件的哈希与原文件一致"


def p4_routine(modality: str):
    def scenario(walk: Walk, home: Home, files: dict) -> str:
        source = files[modality]
        walk("丢进来", lambda: home.add(source))
        assert walk("找到", lambda: home.search(source.name)), "找不到刚放入的数据"
        entry = walk("出结果", lambda: home.analyse(modality, source))

        def trace() -> None:
            assert entry["source"] == str(source) and not entry["stale"]
            assert entry["params"]["modality"] == modality and entry["params"]["command"]
            for table in entry["tables"][:2]:
                assert home.client.get(table["url"]).status_code == 200, table["name"]

        walk("能溯源", trace)
        count = f"{len(entry['figures'])} 张图、{len(entry['tables'])} 个表"
        return f"{count}；{entry['paragraph'].splitlines()[0]}"

    return scenario


def p5_report(walk: Walk, home: Home, files: dict) -> str:
    source = files["metabolomics"]
    walk("丢进来", lambda: home.add(source))
    walk("出结果", lambda: home.analyse("metabolomics", source))
    ready = walk("找到", lambda: [e for e in home.shelf() if e["status"] == "ok"])
    ids = ",".join(str(e["id"]) for e in ready)
    archive = walk("打包", lambda: home.pack("/api/home/export/results", ids=ids))

    def trace() -> None:
        manifest = json.loads(archive.read("manifest.json"))
        assert len(manifest["results"]) == len(ready)
        for result in manifest["results"]:
            assert result["source"] and result["input_sha256"] and result["params"]["command"]
            assert f"result_{result['run']}/方法与结果段落.txt" in manifest["files"]

    walk("能溯源", trace)
    return f"{len(ready)} 个结果打成一包，带来源、参数和段落"


def run(work: Path) -> list[dict]:
    files = make_files(work / "files")
    home = Home(work)
    report: list[dict] = []
    scenarios = [
        ("P1 找最新版", 2, p1_latest),
        ("P2 来源追溯", 2, p2_provenance),
        ("P3 交接", 2, p3_handover),
        *[
            (f"P4 常规分析 {m}", 3, p4_routine(m))
            for m in ("microbiome_16s", "metabolomics", "bulk_rnaseq")
        ],
        ("P5 汇报打包", 3, p5_report),
    ]
    for name, steps, scenario in scenarios:
        walk = Walk(name, steps, report)
        try:
            walk.row["detail"] = scenario(walk, home, files)
            walk.row["ok"] = True
        except Exception as exc:  # 记录失败原因，不中断其余场景
            walk.row["detail"] = f"{type(exc).__name__}: {exc}"[:200]
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--keep", type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        work = args.keep or Path(tmp)
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir(parents=True)
        report = run(work.resolve())
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(r["ok"] for r in report) else 1)


if __name__ == "__main__":
    main()

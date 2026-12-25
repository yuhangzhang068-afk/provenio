"""B4a 数字绑定原型测试：只用合成稿件与合成结果表。

不读取任何真实论文正文，也不触碰真实工作区文件。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from provenio.adapters.binding import (
    bind_report,
    extract_claims,
    load_tables,
    match_claims,
    normalize_number,
    strip_markdown_markers,
)

MANUSCRIPT = """# 合成稿件

我们在 12 只小鼠中比较两组差异，得到 p = 0.0032。
处理组平均藻类丰度提升 18.5%，对照组为 4.2%。
模型 AUC 为 0.87，训练集样本量 46，验证集 12。
编号 D01 与 D02 只是标识符，不应当作数值主张。
"""


@pytest.fixture()
def table_dir(tmp_path: Path) -> Path:
    root = tmp_path / "结果表"
    root.mkdir()
    (root / "统计.csv").write_text(
        "指标,值\np 值,0.0032\nAUC,0.87\n训练样本量,46\n",
        encoding="utf-8",
    )
    (root / "丰度.csv").write_text("组别,丰度\n处理组,18.5%\n对照组,4.2%\n", encoding="utf-8")
    return root


@pytest.mark.unit
def test_extract_claims_skips_identifiers() -> None:
    claims = extract_claims(MANUSCRIPT)
    values = [claim.value for claim in claims]
    assert "0.0032" in values
    assert "18.5" in values
    assert "0.87" in values
    assert "46" in values
    assert "01" not in values, "编号里的数字不应被当作数值主张"
    assert "02" not in values


@pytest.mark.unit
def test_percent_unit_is_captured() -> None:
    claims = extract_claims("提升 18.5%，对照 4.2%。")
    units = {claim.value: claim.unit for claim in claims}
    assert units["18.5"] == "%"
    assert units["4.2"] == "%"


@pytest.mark.unit
def test_strip_markdown_markers_removes_line_prefixes() -> None:
    text = "# 合成稿件\n\n## 结果\n- 列表项 26.42\n1. 编号项 0.0032\n> 引用项 18.5%"
    cleaned = strip_markdown_markers(text)
    assert cleaned == "合成稿件 结果 列表项 26.42 编号项 0.0032 引用项 18.5%"


@pytest.mark.unit
def test_extract_claims_context_has_no_markdown_markers() -> None:
    manuscript = "# 合成稿件\n\n处理组均值 26.42，较对照提升 18.5%。\n- 复测 p = 0.0032。\n"
    claims = {claim.value: claim for claim in extract_claims(manuscript)}
    assert "26.42" in claims and "18.5" in claims and "0.0032" in claims
    for value in ("26.42", "18.5", "0.0032"):
        assert "#" not in claims[value].context, claims[value].context
        assert "# 合成稿件" not in claims[value].context
    assert "- 复测" not in claims["0.0032"].context
    assert "复测 p = 0.0032" in claims["0.0032"].context


@pytest.mark.unit
def test_normalize_number_ignores_trailing_zeros() -> None:
    assert normalize_number(0.00320) == normalize_number(0.0032)
    assert normalize_number(46.0) == "46"


@pytest.mark.unit
def test_match_finds_unique_candidates(table_dir: Path) -> None:
    cells = load_tables(table_dir)
    claims = extract_claims(MANUSCRIPT)
    matches = match_claims(claims, cells)
    by_value = {match.claim.value: match for match in matches}
    assert by_value["0.0032"].status == "unique"
    assert by_value["0.0032"].candidates[0].table == "统计.csv"
    assert by_value["18.5"].status == "unique"
    assert by_value["12"].status == "no_source"


@pytest.mark.unit
def test_summary_reports_coverage(table_dir: Path) -> None:
    report = bind_report(MANUSCRIPT, table_dir)
    summary = report["summary"]
    assert summary["total"] == report["summary"]["total"]
    assert summary["total"] >= 6
    assert summary["unique"] >= 5
    assert summary["no_source"] >= 1
    assert 0 < summary["candidate_coverage"] <= 1
    assert report["tables"] == 2


@pytest.mark.unit
def test_extract_claims_handles_unicode_signs_and_skips_refs() -> None:
    text = (
        "## 7.1　主要结论\n"
        "海马可塑性 ρ = −0.69，P = 0.0005；前额叶 +0.058，"
        "95% 区间 [−0.095, +0.294]，见表5.3-3 与 表 5.4-3。\n"
    )
    claims = extract_claims(text)
    values = [claim.value for claim in claims]
    assert "-0.69" in values and "0.0005" in values and "+0.058" in values
    assert "-0.095" in values and "+0.294" in values
    assert "7.1" not in values
    assert "5.3" not in values and "5.4" not in values and "3" not in values
    assert "95" not in values
    by_value = {claim.value: claim for claim in claims}
    assert by_value["-0.69"].number == -0.69
    assert by_value["-0.69"].tolerance == 0.005
    assert by_value["-0.69"].context.startswith("海马可塑性")


@pytest.mark.unit
def test_ambiguous_values_are_reported_not_guessed(tmp_path: Path) -> None:
    root = tmp_path / "结果表"
    root.mkdir()
    (root / "a.csv").write_text("x\n0.5\n", encoding="utf-8")
    (root / "b.csv").write_text("y\n0.5\n", encoding="utf-8")
    report = bind_report("效应量 0.5。", root)
    match = report["matches"][0]
    assert match["status"] == "ambiguous"
    assert match["candidate_total"] == 2
    assert report["summary"]["ambiguous"] == 1
    assert report["summary"]["unique"] == 0

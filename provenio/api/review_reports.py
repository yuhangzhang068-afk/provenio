"""D3 核对报告、数据可得性声明与返修清单的 Markdown 渲染。"""

from __future__ import annotations

from typing import Any

CATEGORY_LABELS = {
    "no_source": "无候选来源",
    "ambiguous": "多候选未确认",
    "unbound": "未确认来源",
    "stale": "来源已过期",
    "mismatch": "crosscheck 不一致",
    "review": "crosscheck 待人工复核",
    "unchecked": "未做交叉核对",
}



def _cell(text: Any, limit: int = 160) -> str:
    value = str(text or "").replace("|", "\\|").replace("\n", " ").strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"



def _unique(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            result.append(item)
    return result


def data_availability(
    *,
    title: str,
    manuscript_sha256: str,
    counts: dict[str, Any],
    claims: list[dict[str, Any]],
    findings: list[dict[str, Any]],
    crosscheck: dict[str, Any],
    generated_at: str,
) -> str:
    tables = _unique(
        [
            f"{claim['source_path']}"
            + (f"（{claim['source_sheet']}）" if claim.get("source_sheet") else "")
            for claim in claims
            if claim["status"] == "confirmed" and claim.get("source_path")
        ]
    )
    scripts = _unique(
        [
            claim["script_path"]
            for claim in claims
            if claim["status"] == "confirmed" and claim.get("script_path")
        ]
    )
    inputs = _unique(
        [
            item
            for claim in claims
            if claim["status"] == "confirmed"
            for item in (claim.get("input_paths") or [])
            if item
        ]
    )
    required = sum(1 for item in findings if item["severity"] == "required")
    if crosscheck.get("status") == "completed":
        summary = crosscheck.get("summary") or {}
        cross_text = (
            f"crosscheck 已核对 {crosscheck.get('checked', 0)} 条：通过 "
            f"{summary.get('verified', 0)}，不一致 {summary.get('refuted', 0)}，"
            f"无法判定 {summary.get('unverifiable', 0)}，无效 {summary.get('invalid', 0)}。"
        )
    else:
        cross_text = f"crosscheck 未执行（{crosscheck.get('message') or '无已确认绑定'}）。"
    if required == 0 and int(counts.get("total", 0)) > 0:
        status_line = "当前必改项为 0；返修前请作者确认声明中的公开范围与联系方式。"
    elif required == 0:
        status_line = "稿件中未提取到数值主张，请作者人工确认数据可得性表述。"
    else:
        status_line = f"当前仍有 {required} 项必改核对项，处理后再提交返修。"
    lines = [
        "# 数据可得性声明（草稿）",
        "",
        f"稿件《{title}》（SHA-256 前缀 {manuscript_sha256[:12]}）正文共提取 "
        f"{counts.get('total', 0)} 个数值主张，其中 {counts.get('confirmed', 0)} 个已确认绑定到"
        f"可追溯的结果表单元格，{counts.get('stale', 0)} 个因上游文件变化待复核，"
        f"{counts.get('unbound', 0)} 个尚未绑定来源（无候选 {counts.get('no_source', 0)} 个、"
        f"多候选 {counts.get('ambiguous', 0)} 个）。",
        "",
        "## 已登记的数据与分析文件",
        "",
        *([f"- 来源表：{'、'.join(tables)}"] if tables else ["- 来源表：尚无已确认绑定的来源表"]),
        *([f"- 分析脚本：{'、'.join(scripts)}"] if scripts else ["- 分析脚本：尚无已关联脚本"]),
        *([f"- 输入数据：{'、'.join(inputs)}"] if inputs else ["- 输入数据：尚无已关联输入数据"]),
        "",
        "## 核对状态",
        "",
        f"- {cross_text}",
        f"- {status_line}",
        "",
        "本声明由 Provenio 根据本机登记信息自动生成；公开/受控访问范围、仓储地址与联系方式"
        "请作者按期刊要求补充。",
        "",
        f"生成时间：{generated_at}",
        "",
    ]
    return "\n".join(lines)


def revision_checklist_markdown(
    *,
    title: str,
    findings: list[dict[str, Any]],
    generated_at: str,
) -> str:
    required = [item for item in findings if item["severity"] == "required"]
    warnings = [item for item in findings if item["severity"] == "warning"]
    lines = [
        "# 返修所需清单",
        "",
        f"稿件：《{title}》",
        f"生成时间：{generated_at}",
        "",
        f"## 必改项（{len(required)}）",
        "",
    ]
    if required:
        lines += [
            "| 行 | 数字 | 类别 | 原因 | 建议动作 | 原文 |",
            "|---|---|---|---|---|---|",
        ]
        for item in required:
            lines.append(
                f"| L{item['line']} | {_cell(item['value_text'])} | "
                f"{CATEGORY_LABELS.get(item['category'], item['category'])} | "
                f"{_cell(item['reason'])} | {_cell(item['action'])} | {_cell(item['context'])} |"
            )
    else:
        lines.append("无必改项。")
    lines += ["", f"## 提示项（{len(warnings)}）", ""]
    if warnings:
        lines += [
            "| 行 | 数字 | 类别 | 说明 | 建议动作 |",
            "|---|---|---|---|---|",
        ]
        for item in warnings:
            lines.append(
                f"| L{item['line']} | {_cell(item['value_text'])} | "
                f"{CATEGORY_LABELS.get(item['category'], item['category'])} | "
                f"{_cell(item['reason'])} | {_cell(item['action'])} |"
            )
    else:
        lines.append("无提示项。")
    lines.append("")
    return "\n".join(lines)


def review_report_markdown(
    *,
    payload: dict[str, Any],
    claims: list[dict[str, Any]],
    findings: list[dict[str, Any]],
) -> str:
    counts = payload["counts"]
    crosscheck = payload["crosscheck"]
    lines = [
        "# 稿件核对报告",
        "",
        f"- 稿件：《{payload['title']}》",
        f"- 稿件路径：{payload['path']}",
        f"- 稿件 SHA-256：{payload['manuscript_sha256']}",
        f"- 结果表目录：{payload['tables_dir']}",
        f"- 生成时间：{payload['generated_at']}",
        "",
        "## 概况",
        "",
        f"- 数字主张 {counts['total']} 个：已确认 {counts['confirmed']}、待确认 "
        f"{counts['unbound']}、已过期 {counts['stale']}、不一致 {counts['mismatch']}",
        f"- 候选覆盖：{counts['unique']} 唯一匹配 / {counts['ambiguous']} 多候选 / "
        f"{counts['no_source']} 无候选来源（覆盖率 {counts['candidate_coverage'] * 100:.1f}%）",
        f"- crosscheck：{crosscheck.get('status')} · {crosscheck.get('message') or ''}",
        f"- 返修清单：必改 {payload['required_count']} 项 · 提示 {payload['warning_count']} 项",
        "",
        "## 返修所需摘要",
        "",
    ]
    required = [item for item in findings if item["severity"] == "required"]
    if required:
        lines += ["| 行 | 数字 | 类别 | 原因 | 建议动作 |", "|---|---|---|---|---|"]
        for item in required:
            lines.append(
                f"| L{item['line']} | {_cell(item['value_text'])} | "
                f"{CATEGORY_LABELS.get(item['category'], item['category'])} | "
                f"{_cell(item['reason'])} | {_cell(item['action'])} |"
            )
    else:
        lines.append("必改项：无。")
    lines += [
        "",
        "## 数字主张明细",
        "",
        "| 行 | 数字 | 类型 | 状态 | 匹配 | 来源 | crosscheck | 原文 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for claim in claims:
        source = "—"
        if claim.get("source_path"):
            sheet = f" · {claim['source_sheet']}" if claim.get("source_sheet") else ""
            cell = claim.get("source_cell") or ""
            value = claim.get("source_value") or ""
            source = f"{claim['source_path']}{sheet} · {cell} = {value}"
        unit = f" {claim['unit']}" if claim.get("unit") else ""
        lines.append(
            f"| L{claim['line']} | {_cell(claim['value_text'])}{_cell(unit)} | "
            f"{_cell(claim.get('kind'))} | {claim['status']} | {claim['match_status']} | "
            f"{_cell(source)} | {_cell(claim.get('crosscheck_verdict') or '—')} | "
            f"{_cell(claim['context'])} |"
        )
    lines += [
        "",
        "## 数据可得性声明（草稿）",
        "",
        payload["data_availability"],
        "",
        "## 审计包文件",
        "",
        "- review_report.md（本文件）",
        "- review_report.json（结构化结果）",
        "- data_availability.md（数据可得性声明草稿）",
        "- revision_checklist.md（返修所需清单）",
        "- manifest.json（上述文件 sha256 清单）",
        "",
    ]
    return "\n".join(lines)



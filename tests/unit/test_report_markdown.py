"""报告预览 Markdown 渲染与净化（mistune, escape=True）。"""

from __future__ import annotations

import re

import pytest

from provenio.api.report_ops import render_markdown_html


@pytest.mark.unit
def test_render_markdown_html_renders_blocks_without_raw_markers() -> None:
    source = (
        "# 示例报告\n\n"
        "**加粗结论**与正文。\n\n"
        "- 条目一\n"
        "- 条目二\n\n"
        "| 指标 | 数值 |\n"
        "| --- | --- |\n"
        "| p 值 | 0.0032 |\n"
    )
    html = render_markdown_html(source)
    assert "<h1>示例报告</h1>" in html
    assert "<strong>加粗结论</strong>" in html
    assert "<ul>" in html and "<li>条目一</li>" in html
    assert "<table>" in html and "<th>指标</th>" in html and "<td>0.0032</td>" in html
    assert "| --- |" not in html
    visible = re.sub(r"<[^>]+>", "", html)
    assert not any(line.lstrip().startswith("#") for line in visible.splitlines() if line.strip())


@pytest.mark.unit
def test_render_markdown_html_sanitizes_injection_and_dangerous_links() -> None:
    source = (
        "<script>alert(1)</script>\n\n"
        "[点我](javascript:alert(1))\n\n"
        "![图](javascript:alert(1))\n\n"
        '<img src=x onerror="alert(1)">\n'
    )
    html = render_markdown_html(source)
    lowered = html.lower()
    assert "<script" not in lowered
    assert "<img src=x" not in lowered
    assert "javascript:" not in lowered
    assert "#harmful-link" in html
    assert "&lt;script&gt;" in html
    assert "&lt;img src=x onerror=&quot;alert(1)&quot;&gt;" in html

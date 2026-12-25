"""稿件数字绑定：读稿件、抽数值型主张、在结果表里找候选来源（PF1）。

- 稿件：md / txt 直接读 UTF-8；docx 用 docx2txt 取正文（只读）。
- 结果表：csv 与 xlsx（openpyxl 只读），每个数值单元格带相对路径、工作表与
  单元格地址（Excel 写法，如 B7）。
- 匹配：按归一化数值相等找候选；找不到、唯一、多候选分别标 no_source / unique / ambiguous。

**只读**：本模块不修改稿件与结果表；人工确认与写账本由 API 层调用 registry 完成。
开发与测试只用合成稿件与合成结果表；真实论文的试跑由作者在本机执行。
"""

from __future__ import annotations

import bisect
import csv
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_CANDIDATES_PER_CLAIM = 50

# 数值型主张：允许小数、百分号、千分位、科学计数法；排除纯编号片段（如 D01 里的 01）。
CLAIM_RE = re.compile(
    r"(?<![A-Za-z0-9_.\-–−－])"
    r"(?P<value>[+＋\-−－]?(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?(?:[eE][+-]?\d+)?))\s*"
    r"(?P<unit>[%％‰])?"
)

SIGN_TRANSLATION = str.maketrans({"−": "-", "－": "-", "＋": "+"})
HEADING_LINE = re.compile(r"^\s{0,3}#{1,6}(?:\s|$)")
CONFIDENCE_AFTER = re.compile(r"^\s*(?:区间|置信|CI\b|可信区间)")

P_VALUE_PREFIX = re.compile(r"(?i)(?<![A-Za-z])(p|p\s*值)\s*(值)?\s*(=|＝|<|>|≤|≥|≈|~)?\s*$")
EFFECT_PREFIX = re.compile(
    r"(?i)(?<![A-Za-z])(d|r|g|t|f|beta|β|or|hr|rr|eta|η|chi|χ|r2|r²|η2|η²|auc)\s*[=＝≈]\s*$"
)
SAMPLE_PREFIX = re.compile(r"(?i)(?<![A-Za-z])(n|样本量?|例数)\s*[=＝]\s*$")
SAMPLE_SUFFIX = re.compile(r"^\s*(只|例|名|份|人|头|匹|尾|窝|次|周|天|小时|岁|mg|kg|ml|μm)")
NON_CLAIM_BEFORE = re.compile(r"(图|表|第|式|Fig\.?|Figure|Table|Section)\s*$")
NON_CLAIM_AFTER = re.compile(r"^\s*(年|月|日|章|节|页|条|款)")
CITATION_BRACKET = re.compile(r"^[\d,\s–\-]+$")


@dataclass(frozen=True)
class Claim:
    """稿件里的一个数值型主张。"""

    value: str
    number: float
    unit: str | None
    start: int
    end: int
    context: str
    kind: str = "number"
    line: int = 1
    tolerance: float = 0.0

    @property
    def key(self) -> str:
        """归一化后的匹配键（去掉千分位与末尾零）。"""
        return normalize_number(self.number)


@dataclass
class Cell:
    """结果表里的一个数值单元格。"""

    table: str
    rel_path: str
    sheet: str | None
    cell: str
    row: int
    col: str
    value: str
    number: float

    @property
    def locator(self) -> str:
        return f"{self.sheet}!{self.cell}" if self.sheet else self.cell


@dataclass
class Match:
    """一个主张与候选来源的匹配结果。"""

    claim: Claim
    candidates: list[Cell] = field(default_factory=list)
    candidate_total: int = 0

    def __post_init__(self) -> None:
        if not self.candidate_total:
            self.candidate_total = len(self.candidates)

    @property
    def status(self) -> str:
        if not self.candidates:
            return "no_source"
        if len(self.candidates) == 1:
            return "unique"
        return "ambiguous"


@dataclass
class Summary:
    """覆盖率汇总。"""

    total: int = 0
    unique: int = 0
    ambiguous: int = 0
    no_source: int = 0

    @property
    def with_candidate(self) -> int:
        return self.unique + self.ambiguous

    @property
    def candidate_coverage(self) -> float:
        return round(self.with_candidate / self.total, 4) if self.total else 0.0

    @property
    def unique_rate(self) -> float:
        return round(self.unique / self.total, 4) if self.total else 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "total": self.total,
            "with_candidate": self.with_candidate,
            "unique": self.unique,
            "ambiguous": self.ambiguous,
            "no_source": self.no_source,
            "candidate_coverage": self.candidate_coverage,
            "unique_rate": self.unique_rate,
        }


def normalize_number(value: float) -> str:
    """归一化：去掉千分位、去掉多余的尾零，让 0.0032 与 .0032 相等。"""
    if value == int(value):
        return str(int(value))
    return f"{value:.10g}"


def value_tolerance(value_text: str) -> float:
    """稿件写法的半个末位单位：0.0032 → 0.00005；18.5 → 0.05；46 → 0.5。"""
    text = value_text.translate(SIGN_TRANSLATION).replace(",", "").strip()
    match = re.fullmatch(r"[+-]?(\d+)(?:\.(\d+))?(?:[eE]([+-]?\d+))?", text)
    if not match:
        return 0.0
    decimals = len(match.group(2) or "")
    exponent = int(match.group(3) or 0)
    return 0.5 * (10 ** (exponent - decimals))


def read_manuscript(path: str | Path) -> tuple[str, str]:
    """读稿件正文，返回 (格式, 文本)。只支持 md / markdown / txt / docx。"""
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix == ".docx":
        import docx2txt

        return "docx", docx2txt.process(str(source)) or ""
    if suffix in (".md", ".markdown", ".txt"):
        fmt = "md" if suffix in (".md", ".markdown") else "txt"
        return fmt, source.read_text(encoding="utf-8-sig")
    raise ValueError(f"不支持的稿件格式：{source.suffix}（只支持 md / txt / docx）")


def _line_of(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


MARKDOWN_LINE_PREFIX = re.compile(
    r"^\s{0,3}(?:(?:#{1,6}\s*)|(?:>\s*)|(?:[-*+]\s+)|(?:\d+[.)]\s+))+"
)


def strip_markdown_markers(text: str) -> str:
    """去掉每行行首的 Markdown 标记（标题 #、引用 >、列表 - * + / 1.）并合并空白。"""
    parts: list[str] = []
    for line in (text or "").splitlines():
        cleaned = MARKDOWN_LINE_PREFIX.sub("", line).strip()
        if cleaned:
            parts.append(cleaned)
    return " ".join(parts)


def _is_non_claim(text: str, match: re.Match[str]) -> bool:
    """排除明显的非数值主张：标题编号、图号、章节号、日期、置信水平、方括号引用编号。"""
    line_start = text.rfind("\n", 0, match.start()) + 1
    line_end = text.find("\n", match.start())
    line = text[line_start : line_end if line_end != -1 else len(text)]
    if HEADING_LINE.match(line):
        return True
    if match.group("unit"):
        after_unit = text[match.end() : match.end() + 8]
        return bool(CONFIDENCE_AFTER.match(after_unit))
    before = text[max(0, match.start() - 10) : match.start()]
    after = text[match.end() : match.end() + 4]
    if NON_CLAIM_BEFORE.search(before):
        return True
    if NON_CLAIM_AFTER.match(after):
        return True
    left = text[match.start() - 1] if match.start() > 0 else ""
    right = text[match.end() : match.end() + 12]
    return left == "[" and "]" in right and bool(CITATION_BRACKET.match(right.split("]", 1)[0]))


def classify_claim(text: str, start: int, end: int, unit: str | None) -> str:
    """按上下文判定数值类型：percentage / p_value / effect_size / sample_size / number。"""
    if unit in ("%", "％", "‰"):
        return "percentage"
    before = text[max(0, start - 16) : start]
    after = text[end : end + 6]
    if P_VALUE_PREFIX.search(before):
        return "p_value"
    if EFFECT_PREFIX.search(before):
        return "effect_size"
    if SAMPLE_PREFIX.search(before) or SAMPLE_SUFFIX.match(after):
        return "sample_size"
    return "number"


def extract_claims(text: str, *, context_width: int = 40) -> list[Claim]:
    """从稿件文本抽取数值型主张，带上下文、行号与类型。"""
    claims: list[Claim] = []
    for match in CLAIM_RE.finditer(text or ""):
        if _is_non_claim(text, match):
            continue
        raw = match.group("value").translate(SIGN_TRANSLATION)
        try:
            number = float(raw.replace(",", ""))
        except ValueError:
            continue
        line_start = text.rfind("\n", 0, match.start()) + 1
        line_end = text.find("\n", match.end())
        if line_end == -1:
            line_end = len(text)
        line = text[line_start:line_end]
        start = max(0, match.start() - line_start - context_width)
        end = min(len(line), match.end() - line_start + context_width)
        unit = match.group("unit")
        if unit == "％":
            unit = "%"
        claims.append(
            Claim(
                value=raw,
                number=number,
                unit=unit,
                start=match.start(),
                end=match.end(),
                context=strip_markdown_markers(line[start:end]),
                kind=classify_claim(text, match.start(), match.end(), unit),
                line=_line_of(text, match.start()),
                tolerance=value_tolerance(raw),
            )
        )
    return claims


def col_letter(index: int) -> str:
    """1 → A，27 → AA。"""
    letters = ""
    while index > 0:
        index, remainder = divmod(index - 1, 26)
        letters = chr(65 + remainder) + letters
    return letters


def _cell_value(raw: Any) -> float | None:
    if raw is None:
        return None
    if isinstance(raw, (int, float)) and not isinstance(raw, bool):
        return float(raw)
    text = str(raw).strip().replace(",", "")
    # 结果表里的百分号写法（"18.5%"）按数值匹配，百分号本身不参与取值。
    if text.endswith(("%", "％")):
        text = text[:-1].strip()
    if not text:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def read_csv_table(path: Path, rel_path: str | None = None) -> list[Cell]:
    """读 csv：单元格地址按 Excel 写法（首行是第 1 行，首列是 A 列）。"""
    cells: list[Cell] = []
    rel = rel_path or path.name
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh)
        for row_index, row in enumerate(reader, start=1):
            for col_index, raw in enumerate(row, start=1):
                number = _cell_value(raw)
                if number is None:
                    continue
                letters = col_letter(col_index)
                cells.append(
                    Cell(
                        table=path.name,
                        rel_path=rel,
                        sheet=None,
                        cell=f"{letters}{row_index}",
                        row=row_index,
                        col=letters,
                        value=str(raw).strip(),
                        number=number,
                    )
                )
    return cells


def read_xlsx_table(path: Path, rel_path: str | None = None) -> list[Cell]:
    """读 xlsx：工作表名 + 单元格坐标。"""
    from openpyxl import load_workbook

    cells: list[Cell] = []
    rel = rel_path or path.name
    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        for sheet in workbook.worksheets:
            for row in sheet.iter_rows():
                for cell in row:
                    number = _cell_value(cell.value)
                    if number is None:
                        continue
                    letters = col_letter(int(cell.column))
                    cells.append(
                        Cell(
                            table=f"{path.name}#{sheet.title}",
                            rel_path=rel,
                            sheet=sheet.title,
                            cell=f"{letters}{cell.row}",
                            row=int(cell.row),
                            col=letters,
                            value=str(cell.value).strip(),
                            number=number,
                        )
                    )
    finally:
        workbook.close()
    return cells


def load_tables(table_dir: str | Path) -> list[Cell]:
    """读目录下的 csv 与 xlsx 结果表（递归），相对路径以结果表目录为根。"""
    root = Path(table_dir)
    cells: list[Cell] = []
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        suffix = path.suffix.lower()
        if suffix == ".csv":
            cells.extend(read_csv_table(path, rel))
        elif suffix in (".xlsx", ".xlsm"):
            cells.extend(read_xlsx_table(path, rel))
    return cells


def match_claims(claims: list[Claim], cells: list[Cell]) -> list[Match]:
    """按数值容差找候选来源：|单元格数值 − 稿件数值| ≤ 稿件写法末位的半个单位。

    稿件里的数字通常是四舍五入后的写法（0.003214 写成 0.0032），所以用容差而不是
    精确相等。容差范围内有多个单元格时全部列为候选，不替人挑。
    """
    ordered = sorted(cells, key=lambda cell: (cell.number, cell.rel_path, cell.cell))
    numbers = [cell.number for cell in ordered]
    matches: list[Match] = []
    for claim in claims:
        tolerance = claim.tolerance
        low = bisect.bisect_left(numbers, claim.number - tolerance - 1e-12)
        high = bisect.bisect_right(numbers, claim.number + tolerance + 1e-12)
        window = ordered[low:high]
        window = sorted(window, key=lambda cell: (abs(cell.number - claim.number),))
        matches.append(
            Match(
                claim=claim,
                candidates=window[:MAX_CANDIDATES_PER_CLAIM],
                candidate_total=high - low,
            )
        )
    return matches


def summarize(matches: list[Match]) -> Summary:
    """汇总覆盖率。"""
    summary = Summary(total=len(matches))
    for match in matches:
        if match.status == "unique":
            summary.unique += 1
        elif match.status == "ambiguous":
            summary.ambiguous += 1
        else:
            summary.no_source += 1
    return summary


def bind_report(manuscript_text: str, table_dir: str | Path) -> dict[str, Any]:
    """一步到位：抽主张 → 读结果表 → 匹配 → 汇总（只读预览）。"""
    claims = extract_claims(manuscript_text)
    cells = load_tables(table_dir)
    matches = match_claims(claims, cells)
    summary = summarize(matches)
    return {
        "summary": summary.to_dict(),
        "tables": len({cell.rel_path for cell in cells}),
        "cells": len(cells),
        "matches": [
            {
                "value": match.claim.value,
                "unit": match.claim.unit,
                "kind": match.claim.kind,
                "line": match.claim.line,
                "context": match.claim.context,
                "status": match.status,
                "candidates": [
                    {
                        "table": cell.table,
                        "table_path": cell.rel_path,
                        "sheet": cell.sheet,
                        "cell": cell.cell,
                        "locator": cell.locator,
                        "value": cell.value,
                    }
                    for cell in match.candidates[:8]
                ],
                "candidate_total": match.candidate_total,
            }
            for match in matches
        ],
    }

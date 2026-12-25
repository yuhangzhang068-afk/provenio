"""图上圈选返修（S3-W13）：把中文短句意见转成结构化绘图参数改动并重绘。

规则解析保持保守与可逆，不调用外部模型；只识别明确的标题、字号、配色、尺寸、
样本量与统计方法标注指令，识别不到时给出可用句式提示，不猜测修改。
框选坐标只作为返修位置记录进历史，不改变数据或裁剪图片。
"""

from __future__ import annotations

import re
from typing import Any

from provenio.adapters import plotting

SUPPORTED_HINT = (
    "支持的说法示例：「标题改成 我的标题」「放大标签字号」「字号放大 1.3 倍」"
    "「配色改成色盲友好」「配色改成灰度」「图宽改为 120 mm」「图高改为 90 mm」"
    "「标注样本量」「标注统计方法」；可同时写多条，用逗号或分号隔开。"
)


class RevisionError(ValueError):
    """返修意见无法解析或选择区域不合法。"""


def normalize_selection(selection: dict[str, Any] | None) -> dict[str, float] | None:
    if not selection:
        return None
    try:
        x0 = float(selection.get("x0"))
        y0 = float(selection.get("y0"))
        x1 = float(selection.get("x1"))
        y1 = float(selection.get("y1"))
    except (TypeError, ValueError):
        raise RevisionError("框选区域坐标必须是数字 (x0, y0, x1, y1)") from None
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    x0, x1 = max(0.0, min(100.0, x0)), max(0.0, min(100.0, x1))
    y0, y1 = max(0.0, min(100.0, y0)), max(0.0, min(100.0, y1))
    if x1 - x0 < 0.5 or y1 - y0 < 0.5:
        raise RevisionError("框选区域太小，请在图上拖出更大的矩形")
    return {"x0": round(x0, 2), "y0": round(y0, 2), "x1": round(x1, 2), "y1": round(y1, 2)}


def _record(changes: dict[str, Any], key: str, before: Any, after: Any) -> None:
    if before != after:
        changes[key] = {"before": before, "after": after}


def parse_instruction(
    instruction: str, spec: dict[str, Any], title: str
) -> tuple[dict[str, Any], str, dict[str, Any], list[str]]:
    """返回 (changes, new_title, new_spec, notes)；changes 为结构化改前/改后记录。"""
    text = str(instruction or "").strip()
    if not text:
        raise RevisionError("请写一句修改意见，例如「标题改成 中文标题」或「放大标签字号」")
    if len(text) > 300:
        raise RevisionError("修改意见过长（最多 300 字），请精简为一两句明确的指令")

    before = dict(spec)
    after = dict(spec)
    new_title = title
    changes: dict[str, Any] = {}
    notes: list[str] = []
    matched = False

    title_match = re.search(
        r"标题\s*(?:改成|改为|设为|换成|用)\s*[「『\"'“”]?(.+?)[」』\"'“”]?\s*(?:$|[，,；;。])",
        text,
    )
    if title_match:
        value = title_match.group(1).strip().strip("「」『』\"'“”")
        if value:
            new_title = value
            _record(changes, "title", title, new_title)
            notes.append(f"标题改为「{new_title}」")
            matched = True

    if re.search(r"色盲|okabe|Okabe|OKABE", text):
        palette = "okabe_ito"
    elif re.search(r"灰度|灰色|黑白", text):
        palette = "gray"
    elif re.search(r"柔和", text):
        palette = "soft"
    elif re.search(r"冷色", text):
        palette = "cool"
    elif re.search(r"默认配色", text):
        palette = "default"
    else:
        palette = ""
    if palette and re.search(r"配色|颜色|色板|调色|色盲|灰度|柔和|冷色", text):
        after["palette"] = palette
        after.pop("colors", None)
        _record(changes, "spec.palette", before.get("palette", "default"), palette)
        label = {
            "okabe_ito": "色盲友好（Okabe-Ito）",
            "gray": "灰度",
            "soft": "柔和",
            "cool": "冷色",
            "default": "默认",
        }[palette]
        notes.append(f"配色改为{label}")
        matched = True

    size_match = re.search(
        r"(?:图)?宽(?:度)?[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(?:mm|毫米)", text, re.IGNORECASE
    )
    if size_match:
        width = float(size_match.group(1))
        if not (20 <= width <= 500):
            raise RevisionError("图宽需在 20 到 500 毫米之间")
        after["width_mm"] = width
        _record(changes, "spec.width_mm", before.get("width_mm", 85.0), width)
        notes.append(f"图宽改为 {width:g} mm")
        matched = True

    height_match = re.search(
        r"(?:图)?高(?:度)?[^0-9]{0,8}(\d+(?:\.\d+)?)\s*(?:mm|毫米)", text, re.IGNORECASE
    )
    if height_match:
        height = float(height_match.group(1))
        if not (20 <= height <= 500):
            raise RevisionError("图高需在 20 到 500 毫米之间")
        after["height_mm"] = height
        _record(changes, "spec.height_mm", before.get("height_mm"), height)
        notes.append(f"图高改为 {height:g} mm")
        matched = True

    font_match = re.search(
        r"(?:字号|字体|标签|文字|标题)[^。；;]*?(放大|变大|加大|缩小|变小)"
        r"[^0-9]{0,6}(\d+(?:\.\d+)?)?\s*(倍)?",
        text,
    )
    if font_match:
        direction = font_match.group(1)
        number = font_match.group(2)
        has_ratio = bool(font_match.group(3)) or (
            number is not None and 0.6 <= float(number) <= 3.0 and "mm" not in text
        )
        factor = float(number) if (number and has_ratio) else 1.25
        if direction in ("缩小", "变小"):
            factor = 1.0 / factor if factor > 1.0 else factor
        current_scale = float(before.get("font_scale") or 1.0)
        new_scale = round(max(0.6, min(2.5, current_scale * factor)), 2)
        if new_scale == current_scale:
            raise RevisionError("字号倍率已达上下限（0.6 到 2.5 倍）")
        after["font_scale"] = new_scale
        _record(changes, "spec.font_scale", current_scale, new_scale)
        notes.append(f"字号倍率改为 {new_scale:g} 倍")
        matched = True

    if re.search(r"(?:标注|加上|添加|显示).{0,8}(?:样本量|例数|n\s*数)", text, re.IGNORECASE):
        after["show_n"] = True
        _record(changes, "spec.show_n", bool(before.get("show_n", False)), True)
        notes.append("图底标注样本量")
        matched = True

    if re.search(r"(?:标注|加上|添加|显示).{0,8}(?:统计方法|检验方法|统计检验)", text):
        note_match = re.search(r"(?:统计方法|检验方法|统计检验)\s*[：:]\s*([^，,；;。]+)", text)
        value = (note_match.group(1).strip() if note_match else "") or "见方法学段落"
        after["stats_note"] = value[:120]
        _record(changes, "spec.stats_note", before.get("stats_note", ""), after["stats_note"])
        notes.append(f"图底标注统计方法（{after['stats_note']}）")
        matched = True

    if not matched:
        raise RevisionError(f"没有识别到可执行的修改。{SUPPORTED_HINT}")

    # 先校验新参数能被 ChartSpec 接受，不触碰数据
    try:
        plotting.ChartSpec(**after)
    except (TypeError, plotting.ChartError) as exc:
        raise RevisionError(f"修改后的绘图参数不合法：{exc}") from exc
    return changes, new_title, after, notes


__all__ = ["RevisionError", "SUPPORTED_HINT", "normalize_selection", "parse_instruction"]

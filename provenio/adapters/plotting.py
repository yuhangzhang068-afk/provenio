"""PW-W1 快速出图：同一套 matplotlib 渲染同时产出预览 SVG 与导出 SVG/PDF/PNG。

支持的图型：箱线图、小提琴图、柱状图、散点图、相关性热图、火山图。
预览与导出来自同一个函数，保证所见即所得；按毫米指定论文版心尺寸。
"""

from __future__ import annotations

import io
import math
import threading
from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.lines import Line2D
from matplotlib.patches import Patch

CHART_TYPES = ("box", "violin", "bar", "scatter", "heatmap", "volcano")
EXPORT_FORMATS = ("svg", "pdf", "png")
PNG_DPI = 300

PALETTES: dict[str, list[str]] = {
    "default": [
        "#4C78A8",
        "#F58518",
        "#54A24B",
        "#E45756",
        "#72B7B2",
        "#B279A2",
        "#EECA3B",
        "#9D755D",
        "#BAB0AC",
        "#2F4B7C",
    ],
    "okabe_ito": [
        "#E69F00",
        "#56B4E9",
        "#009E73",
        "#F0E442",
        "#0072B2",
        "#D55E00",
        "#CC79A7",
        "#000000",
    ],
    "soft": [
        "#A6CEE3",
        "#FDBF6F",
        "#B2DF8A",
        "#FB9A99",
        "#CAB2D6",
        "#FFED6F",
        "#1F78B4",
        "#33A02C",
    ],
    "cool": [
        "#1B9E77",
        "#2C7BB6",
        "#7570B3",
        "#66A61E",
        "#386CB0",
        "#B3CDE3",
        "#7FC97F",
        "#80B1D3",
    ],
    "gray": ["#222222", "#555555", "#888888", "#AAAAAA", "#CCCCCC", "#444444"],
}

_RENDER_LOCK = threading.Lock()

STYLE_RC = {
    "font.family": "sans-serif",
    "font.sans-serif": [
        "PingFang SC",
        "Arial Unicode MS",
        "Hiragino Sans GB",
        "Heiti SC",
        "Microsoft YaHei",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ],
    "axes.unicode_minus": False,
    "font.size": 9,
    "axes.labelsize": 9,
    "axes.titlesize": 10,
    "xtick.labelsize": 8,
    "ytick.labelsize": 8,
    "legend.fontsize": 8,
    "axes.spines.top": False,
    "axes.spines.right": False,
    "svg.fonttype": "path",
}

STYLE_PRESETS: dict[str, dict] = {
    "paper": {"label": "论文", "width_mm": 85.0, "font_scale": 1.0, "line_scale": 1.0},
    "ppt": {"label": "PPT", "width_mm": 254.0, "font_scale": 1.7, "line_scale": 1.4},
    "poster": {"label": "海报", "width_mm": 160.0, "font_scale": 2.2, "line_scale": 1.8},
}
STYLE_RC_KEYS = (
    "font.size",
    "axes.labelsize",
    "axes.titlesize",
    "xtick.labelsize",
    "ytick.labelsize",
    "legend.fontsize",
)


class ChartError(ValueError):
    """绘图参数或数据不满足要求（中文消息直接展示给作者）。"""


@dataclass
class ChartSpec:
    chart: str = "box"
    x: str | None = None
    y: list[str] = field(default_factory=list)
    hue: str | None = None
    palette: str = "default"
    colors: list[str] = field(default_factory=list)
    width_mm: float = 85.0
    height_mm: float | None = None
    title: str = ""
    error: str = "sd"
    fc_threshold: float = 1.0
    p_threshold: float = 0.05
    png_dpi: int = PNG_DPI
    font_scale: float = 1.0
    show_n: bool = False
    stats_note: str = ""

    def __post_init__(self) -> None:
        scale = float(self.font_scale)
        if not (0.6 <= scale <= 3.0):
            raise ChartError("字号倍率需在 0.6 到 3 之间")
        self.font_scale = scale
        self.stats_note = str(self.stats_note or "").strip()[:120]
        self.show_n = bool(self.show_n)
        if isinstance(self.y, str):
            self.y = [self.y]


def palette_colors(spec: ChartSpec) -> list[str]:
    if spec.colors:
        valid = [c for c in (str(item).strip() for item in spec.colors) if c]
        if valid:
            return valid
    return PALETTES.get(spec.palette, PALETTES["default"])


def _color_at(colors: list[str], index: int) -> str:
    return colors[index % len(colors)]


def _need_col(df: pd.DataFrame, name: str | None, role: str) -> str:
    if not name:
        raise ChartError(f"请选择{role}列")
    if name not in df.columns:
        raise ChartError(f"{role}列不存在：{name}")
    return name


def _numeric_series(df: pd.DataFrame, name: str, role: str) -> pd.Series:
    series = pd.to_numeric(df[name], errors="coerce")
    non_null = df[name].notna()
    if non_null.any() and series[non_null].isna().all():
        raise ChartError(f"{role}列「{name}」不是数值列")
    return series


def _categorical_series(df: pd.DataFrame, name: str) -> pd.Series:
    series = df[name]
    if pd.api.types.is_numeric_dtype(series):
        return series.map(lambda value: f"{value:g}" if pd.notna(value) else value)
    return series.astype(str).where(series.notna())


def _categories(series: pd.Series) -> list[str]:
    values = series.dropna().map(str)
    return sorted(values.unique(), key=lambda item: _sort_key(item))


def _sort_key(value: str) -> tuple[int, float, str]:
    try:
        return (0, float(value), value)
    except ValueError:
        return (1, 0.0, value)


def _ordered_hues(series: pd.Series) -> list[str]:
    return _categories(series)


def _apply_axes_labels(ax, x_label: str | None, y_label: str | None, title: str) -> None:
    if x_label:
        ax.set_xlabel(x_label)
    if y_label:
        ax.set_ylabel(y_label)
    if title:
        ax.set_title(title)


def _draw_single_dist(
    ax,
    datasets: list[np.ndarray],
    positions: list[float],
    width: float,
    color: str,
    kind: str,
) -> None:
    if kind == "box":
        ax.boxplot(
            datasets,
            positions=positions,
            widths=width,
            patch_artist=True,
            manage_ticks=False,
            showfliers=False,
            medianprops={"color": "#1a1a1a", "linewidth": 1.0},
            whiskerprops={"linewidth": 0.8},
            capprops={"linewidth": 0.8},
            boxprops={
                "linewidth": 0.8,
                "edgecolor": "#333333",
                "facecolor": color,
            },
        )
    else:
        parts = ax.violinplot(datasets, positions=positions, widths=width, showmedians=True)
        for body in parts["bodies"]:
            body.set_facecolor(color)
            body.set_edgecolor("#333333")
            body.set_alpha(0.85)
            body.set_linewidth(0.6)
        for key in ("cmedians", "cmins", "cmaxes", "cbars"):
            if key in parts:
                parts[key].set_color("#222222")
                parts[key].set_linewidth(0.8)


def _draw_grouped_boxes(
    ax, df: pd.DataFrame, spec: ChartSpec, colors: list[str], kind: str
) -> None:
    x_col = _need_col(df, spec.x, "X")
    y_col = _need_col(df, spec.y[0] if spec.y else None, "Y")
    y = _numeric_series(df, y_col, "Y")
    x = _categorical_series(df, x_col)
    hue = _categorical_series(df, spec.hue) if spec.hue else None
    data = pd.DataFrame({"x": x, "y": y})
    if hue is not None:
        data["hue"] = hue
    data = data.dropna(subset=["x", "y"])
    if len(data) == 0:
        raise ChartError("去掉缺失值后没有可画的样本")
    cats = _categories(data["x"])
    if hue is None:
        for i, cat in enumerate(cats):
            values = data.loc[data["x"] == cat, "y"].to_numpy(dtype=float)
            if len(values) == 0:
                continue
            _draw_single_dist(ax, [values], [float(i)], 0.62, _color_at(colors, i), kind)
    else:
        hues = _ordered_hues(data["hue"])
        width = 0.72
        sub_width = width / max(len(hues), 1)
        legend_handles = []
        for j, hue_value in enumerate(hues):
            color = _color_at(colors, j)
            offset = (j - (len(hues) - 1) / 2) * sub_width
            positions: list[float] = []
            datasets: list[np.ndarray] = []
            for i, cat in enumerate(cats):
                values = data.loc[(data["x"] == cat) & (data["hue"] == hue_value), "y"]
                arr = values.to_numpy(dtype=float)
                if len(arr) == 0:
                    continue
                positions.append(i + offset)
                datasets.append(arr)
            if positions:
                _draw_single_dist(ax, datasets, positions, sub_width * 0.84, color, kind)
            legend_handles.append(Patch(facecolor=color, edgecolor="none", label=str(hue_value)))
        ax.legend(handles=legend_handles, title=spec.hue, frameon=False, loc="best")
    ax.set_xticks(range(len(cats)))
    ax.set_xticklabels(
        cats,
        rotation=0 if len(cats) <= 6 else 30,
        ha="center" if len(cats) <= 6 else "right",
    )
    _apply_axes_labels(ax, spec.x, spec.y[0] if spec.y else y_col, spec.title)


def _draw_bar(ax, df: pd.DataFrame, spec: ChartSpec, colors: list[str]) -> None:
    x_col = _need_col(df, spec.x, "X")
    y_col = _need_col(df, spec.y[0] if spec.y else None, "Y")
    y = _numeric_series(df, y_col, "Y")
    x = _categorical_series(df, x_col)
    hue = _categorical_series(df, spec.hue) if spec.hue else None
    data = pd.DataFrame({"x": x, "y": y})
    if hue is not None:
        data["hue"] = hue
    data = data.dropna(subset=["x", "y"])
    if len(data) == 0:
        raise ChartError("去掉缺失值后没有可画的样本")
    if spec.error not in ("sd", "sem", "none"):
        raise ChartError("误差线只能是 sd、sem 或 none")
    cats = _categories(data["x"])

    def summary(values: np.ndarray) -> tuple[float, float]:
        mean = float(np.mean(values))
        if spec.error == "sd" and len(values) > 1:
            return mean, float(np.std(values, ddof=1))
        if spec.error == "sem" and len(values) > 1:
            return mean, float(np.std(values, ddof=1) / math.sqrt(len(values)))
        return mean, 0.0

    def draw(positions, heights, errors, width, color) -> None:
        ax.bar(
            positions,
            heights,
            width=width,
            color=color,
            edgecolor="#333333",
            linewidth=0.6,
            yerr=errors if spec.error != "none" else None,
            error_kw={"elinewidth": 0.8, "capsize": 2, "ecolor": "#333333"},
        )

    if hue is None:
        for i, cat in enumerate(cats):
            values = data.loc[data["x"] == cat, "y"].to_numpy(dtype=float)
            if len(values) == 0:
                continue
            mean, err = summary(values)
            draw([i], [mean], [err], 0.62, _color_at(colors, i))
    else:
        hues = _ordered_hues(data["hue"])
        width = 0.7
        sub_width = width / max(len(hues), 1)
        legend_handles = []
        for j, hue_value in enumerate(hues):
            color = _color_at(colors, j)
            offset = (j - (len(hues) - 1) / 2) * sub_width
            positions, heights, errors = [], [], []
            for i, cat in enumerate(cats):
                values = data.loc[(data["x"] == cat) & (data["hue"] == hue_value), "y"]
                arr = values.to_numpy(dtype=float)
                if len(arr) == 0:
                    continue
                mean, err = summary(arr)
                positions.append(i + offset)
                heights.append(mean)
                errors.append(err)
            if positions:
                draw(positions, heights, errors, sub_width * 0.8, color)
            legend_handles.append(Patch(facecolor=color, edgecolor="none", label=str(hue_value)))
        ax.legend(handles=legend_handles, title=spec.hue, frameon=False, loc="best")
    ax.set_xticks(range(len(cats)))
    ax.set_xticklabels(
        cats,
        rotation=0 if len(cats) <= 6 else 30,
        ha="center" if len(cats) <= 6 else "right",
    )
    _apply_axes_labels(ax, spec.x, spec.y[0] if spec.y else y_col, spec.title)


def _draw_scatter(ax, df: pd.DataFrame, spec: ChartSpec, colors: list[str]) -> None:
    x_col = _need_col(df, spec.x, "X")
    y_col = _need_col(df, spec.y[0] if spec.y else None, "Y")
    x = _numeric_series(df, x_col, "X")
    y = _numeric_series(df, y_col, "Y")
    data = pd.DataFrame({"x": x, "y": y})
    if spec.hue:
        if spec.hue not in df.columns:
            raise ChartError(f"分组列不存在：{spec.hue}")
        data["hue"] = _categorical_series(df, spec.hue)
    data = data.dropna(subset=["x", "y"])
    if len(data) == 0:
        raise ChartError("去掉缺失值后没有可画的样本")
    if spec.hue:
        handles = []
        for index, hue_value in enumerate(_ordered_hues(data["hue"])):
            subset = data[data["hue"] == hue_value]
            color = _color_at(colors, index)
            ax.scatter(
                subset["x"],
                subset["y"],
                s=18,
                color=color,
                alpha=0.8,
                linewidths=0,
                label=str(hue_value),
            )
            handles.append(
                Line2D(
                    [],
                    [],
                    marker="o",
                    linestyle="",
                    markersize=4,
                    color=color,
                    label=str(hue_value),
                )
            )
        ax.legend(handles=handles, title=spec.hue, frameon=False, loc="best")
    else:
        ax.scatter(data["x"], data["y"], s=18, color=_color_at(colors, 0), alpha=0.8, linewidths=0)
    _apply_axes_labels(ax, spec.x, spec.y[0] if spec.y else y_col, spec.title)


def _draw_heatmap(fig, ax, df: pd.DataFrame, spec: ChartSpec) -> None:
    numeric_cols = [str(col) for col in df.columns if pd.api.types.is_numeric_dtype(df[col])]
    chosen = [col for col in (spec.y or []) if col]
    if chosen:
        missing = [col for col in chosen if col not in df.columns]
        if missing:
            raise ChartError(f"Y 列不存在：{'、'.join(missing)}")
        for col in chosen:
            _numeric_series(df, col, "Y")
        numeric_cols = chosen
    if len(numeric_cols) < 2:
        raise ChartError("热图至少需要选择两列数值列")
    corr = df[numeric_cols].apply(pd.to_numeric, errors="coerce").corr()
    matrix = corr.to_numpy(dtype=float)
    image = ax.imshow(matrix, cmap="RdBu_r", vmin=-1, vmax=1, aspect="auto")
    ax.set_xticks(range(len(numeric_cols)))
    ax.set_xticklabels(numeric_cols, rotation=45, ha="right")
    ax.set_yticks(range(len(numeric_cols)))
    ax.set_yticklabels(numeric_cols)
    ax.spines["top"].set_visible(True)
    ax.spines["right"].set_visible(True)
    if len(numeric_cols) <= 12:
        for i in range(len(numeric_cols)):
            for j in range(len(numeric_cols)):
                value = matrix[i, j]
                if not math.isnan(value):
                    ax.text(
                        j,
                        i,
                        f"{value:.2f}",
                        ha="center",
                        va="center",
                        fontsize=6 if len(numeric_cols) <= 8 else 5,
                        color="white" if abs(value) > 0.6 else "#222222",
                    )
    colorbar = fig.colorbar(image, ax=ax, fraction=0.046, pad=0.04)
    colorbar.ax.tick_params(labelsize=7)
    colorbar.set_label("Pearson r", fontsize=8)
    if spec.title:
        ax.set_title(spec.title)


def _draw_volcano(ax, df: pd.DataFrame, spec: ChartSpec, colors: list[str]) -> None:
    x_col = _need_col(df, spec.x, "X")
    y_col = _need_col(df, spec.y[0] if spec.y else None, "Y")
    x = _numeric_series(df, x_col, "X")
    p = _numeric_series(df, y_col, "Y")
    data = pd.DataFrame({"x": x, "p": p}).dropna()
    if len(data) == 0:
        raise ChartError("去掉缺失值后没有可画的样本")
    if (data["p"] <= 0).any() or (data["p"] > 1).any():
        raise ChartError("火山图 Y 列应为 p 值（大于 0 且不超过 1）")
    fc = float(spec.fc_threshold)
    pth = float(spec.p_threshold)
    if fc <= 0:
        raise ChartError("倍数变化阈值必须大于 0")
    if not (0 < pth <= 1):
        raise ChartError("p 值阈值必须在 0 到 1 之间")
    neglog = -np.log10(data["p"].to_numpy(dtype=float))
    xv = data["x"].to_numpy(dtype=float)
    up = (xv >= fc) & (data["p"].to_numpy(dtype=float) < pth)
    down = (xv <= -fc) & (data["p"].to_numpy(dtype=float) < pth)
    rest = ~(up | down)
    up_color = "#D55E00"
    down_color = "#0072B2"
    neutral = "#BDBDBD"
    ax.scatter(xv[rest], neglog[rest], s=14, color=neutral, linewidths=0, alpha=0.85)
    ax.scatter(xv[up], neglog[up], s=16, color=up_color, linewidths=0, alpha=0.9)
    ax.scatter(xv[down], neglog[down], s=16, color=down_color, linewidths=0, alpha=0.9)
    ax.axvline(fc, color="#666666", linestyle="--", linewidth=0.7)
    ax.axvline(-fc, color="#666666", linestyle="--", linewidth=0.7)
    ax.axhline(-math.log10(pth), color="#666666", linestyle="--", linewidth=0.7)
    handles = [
        Line2D(
            [],
            [],
            marker="o",
            linestyle="",
            markersize=4,
            color=up_color,
            label=f"上调 {int(up.sum())}",
        ),
        Line2D(
            [],
            [],
            marker="o",
            linestyle="",
            markersize=4,
            color=down_color,
            label=f"下调 {int(down.sum())}",
        ),
        Line2D(
            [],
            [],
            marker="o",
            linestyle="",
            markersize=4,
            color=neutral,
            label=f"无差异 {int(rest.sum())}",
        ),
    ]
    ax.legend(handles=handles, frameon=False, loc="best", fontsize=7)
    _apply_axes_labels(ax, "log2 倍数变化 (log2FC)", "-log10(P 值)", spec.title)


def _figure_text_items(fig: Figure) -> list:
    items = list(fig.texts)
    for ax in fig.axes:
        items.extend([ax.title, ax.xaxis.label, ax.yaxis.label])
        for axis in (ax.xaxis, ax.yaxis):
            for tick in list(axis.get_major_ticks()) + list(axis.get_minor_ticks()):
                items.append(tick.label1)
                items.append(tick.label2)
        items.extend(list(ax.texts))
        legend = ax.get_legend()
        if legend is not None:
            items.extend(list(legend.get_texts()))
    return items


def detect_label_overlaps(fig: Figure, limit: int = 6) -> list[dict]:
    """用 matplotlib renderer 的真实显示包围盒检查标签重叠，返回重叠比例高的标签对。"""
    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    boxes: list[tuple[str, object]] = []
    for text in _figure_text_items(fig):
        if not text.get_visible():
            continue
        content = str(text.get_text() or "").strip()
        if not content:
            continue
        bbox = text.get_window_extent(renderer=renderer)
        if bbox.width <= 0 or bbox.height <= 0:
            continue
        boxes.append((content, bbox))
    pairs: list[dict] = []
    for i in range(len(boxes)):
        text_a, box_a = boxes[i]
        area_a = float(box_a.width * box_a.height)
        for j in range(i + 1, len(boxes)):
            text_b, box_b = boxes[j]
            width = min(box_a.x1, box_b.x1) - max(box_a.x0, box_b.x0)
            height = min(box_a.y1, box_b.y1) - max(box_a.y0, box_b.y0)
            if width <= 1 or height <= 1:
                continue
            overlap = float(width * height)
            smaller = min(area_a, float(box_b.width * box_b.height))
            ratio = overlap / smaller if smaller > 0 else 0.0
            if overlap > 4.0 and ratio > 0.18:
                pairs.append(
                    {"a": text_a[:40], "b": text_b[:40], "ratio": round(ratio, 2)}
                )
    pairs.sort(key=lambda item: float(item["ratio"]), reverse=True)
    return pairs[:limit]


def _default_height_mm(spec: ChartSpec) -> float:
    if spec.height_mm and spec.height_mm > 0:
        return float(spec.height_mm)
    if spec.chart == "heatmap":
        return max(60.0, min(160.0, spec.width_mm * 0.9))
    return max(50.0, min(160.0, spec.width_mm * 0.7))


def styled_rc(style: str = "paper") -> dict:
    """风格预设：论文 / PPT / 海报 只放大字号与线宽，不改图型与数据。"""
    if style not in STYLE_PRESETS:
        raise ChartError(f"不支持的风格预设：{style}")
    preset = STYLE_PRESETS[style]
    rc = dict(STYLE_RC)
    font_scale = float(preset["font_scale"])
    line_scale = float(preset["line_scale"])
    for key in STYLE_RC_KEYS:
        rc[key] = round(float(rc[key]) * font_scale, 2)
    rc["lines.linewidth"] = round(1.5 * line_scale, 2)
    rc["patch.linewidth"] = round(0.8 * line_scale, 2)
    return rc


def _sample_size_text(df: pd.DataFrame, spec: ChartSpec) -> str:
    if spec.x and spec.x in df.columns and int(df[spec.x].nunique(dropna=True)) <= 12:
        counts = df[spec.x].astype(str).value_counts()
        parts = [f"{key} n={int(counts[key])}" for key in sorted(counts.index)]
        return "样本量：" + "，".join(parts)
    return f"样本量：n={len(df)}"


def render_chart(
    df: pd.DataFrame,
    spec: ChartSpec,
    fmt: str = "svg",
    style: str = "paper",
    report: dict | None = None,
) -> bytes:
    """渲染图表并返回字节（svg / pdf / png）；style 为论文/PPT/海报风格预设。"""
    if fmt not in EXPORT_FORMATS:
        raise ChartError(f"不支持的导出格式：{fmt}")
    if spec.chart not in CHART_TYPES:
        raise ChartError(f"不支持的图型：{spec.chart}")
    if not (20 <= float(spec.width_mm) <= 500):
        raise ChartError("图宽需在 20 到 500 毫米之间")
    if spec.height_mm is not None and not (20 <= float(spec.height_mm) <= 500):
        raise ChartError("图高需在 20 到 500 毫米之间")
    width_in = float(spec.width_mm) / 25.4
    height_in = _default_height_mm(spec) / 25.4
    colors = palette_colors(spec)
    rc = styled_rc(style)
    if spec.font_scale != 1.0:
        for key in STYLE_RC_KEYS:
            rc[key] = round(float(rc[key]) * spec.font_scale, 2)
    dpi = PNG_DPI if fmt == "png" else 100
    with _RENDER_LOCK, rc_context(rc):
        fig = Figure(figsize=(width_in, height_in), dpi=dpi)
        FigureCanvasAgg(fig)
        ax = fig.add_subplot(111)
        if spec.chart in ("box", "violin"):
            _draw_grouped_boxes(ax, df, spec, colors, spec.chart)
        elif spec.chart == "bar":
            _draw_bar(ax, df, spec, colors)
        elif spec.chart == "scatter":
            _draw_scatter(ax, df, spec, colors)
        elif spec.chart == "heatmap":
            _draw_heatmap(fig, ax, df, spec)
        else:
            _draw_volcano(ax, df, spec, colors)
        if spec.chart != "heatmap":
            fig.tight_layout(pad=0.4)
        note_parts: list[str] = []
        if spec.show_n:
            note_parts.append(_sample_size_text(df, spec))
        if spec.stats_note:
            note_parts.append(f"统计方法：{spec.stats_note}")
        if note_parts:
            fig.subplots_adjust(bottom=max(0.24, 0.2 + 0.055 * len(note_parts)))
            fig.text(
                0.01,
                0.015,
                " ｜ ".join(note_parts),
                fontsize=float(rc["xtick.labelsize"]),
                color="#333333",
                ha="left",
                va="bottom",
            )
        if report is not None:
            report["label_overlaps"] = detect_label_overlaps(fig)
        buf = io.BytesIO()
        # 不用 bbox_inches="tight"：它会按内容裁边，导出的宽度就不再是作者指定的期刊版心尺寸
        save_kwargs: dict = {"format": fmt}
        if fmt == "png":
            save_kwargs["dpi"] = spec.png_dpi or PNG_DPI
        fig.savefig(buf, **save_kwargs)
        return buf.getvalue()

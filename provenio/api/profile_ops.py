"""个人偏好与规则边界档案（P5 V10）。

存在数据目录 profile/profile.json（不进仓库），改完下一次操作即生效；每次保存留一版。
分层：系统默认 < 作者档案 < 课题覆盖 < 单次覆盖。
硬规则（保护路径、禁用通道、禁用措辞）下层只能加严，不能放松。
"""

from __future__ import annotations

import difflib
import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError


class ProfileError(ValueError):
    """可直接展示给使用者的错误。"""


class _Section(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Analysis(_Section):
    """统计与分析默认（传给 OmicsFlow）。"""

    alpha: float | None = Field(None, gt=0, lt=1, description="显著性阈值 / alpha")
    alpha_da: float | None = Field(None, gt=0, lt=1, description="16S 差异丰度 q 阈值 / DA q")
    permutations: int | None = Field(None, ge=99, le=99999, description="16S 置换次数")
    seed: int | None = Field(None, ge=0, description="随机种子（16S、代谢组） / seed")
    impute: str | None = Field(None, pattern="^(knn|median)$", description="代谢组缺失值填补")
    normalize: str | None = Field(None, pattern="^(pqn|none)$", description="代谢组归一化")


class Answering(_Section):
    """查找与问答规则。"""

    min_relevance: float = Field(0.06, ge=0, le=1, description="低于此相关度视为资料里没有")
    max_results: int = Field(12, ge=1, le=12, description="最多列出几条")


class Wording(_Section):
    """表述规则（进入结果段落与导出）。"""

    forbidden_phrases: list[str] = Field(default_factory=list, description="段落里不得出现的措辞")
    note_unverified: bool = Field(True, description="段落末尾注明结论未经核实")
    closing_sentence: str = Field("", description="附在段落末尾的固定句子")


class Boundary(_Section):
    """数据边界（硬规则）。"""

    protected_paths: list[str] = Field(default_factory=list, description="永不导出、不送模型的目录")
    disabled_channels: list[str] = Field(default_factory=list, description="禁用的生成通道 c1/c2")


class Scanning(_Section):
    """扫描与分类规则。"""

    skip_dirs: list[str] = Field(default_factory=list, description="放入文件夹时跳过的目录名")
    project_names: dict[str, str] = Field(default_factory=dict, description="目录名→课题名")


class Profile(_Section):
    analysis: Analysis = Field(default_factory=Analysis)
    answering: Answering = Field(default_factory=Answering)
    wording: Wording = Field(default_factory=Wording)
    boundary: Boundary = Field(default_factory=Boundary)
    scanning: Scanning = Field(default_factory=Scanning)
    projects: dict[str, dict[str, dict[str, Any]]] = Field(
        default_factory=dict, description="课题覆盖：课题名→分区→字段"
    )


# 这些字段下层只能追加（硬规则）
HARD_LISTS = {
    ("boundary", "protected_paths"),
    ("boundary", "disabled_channels"),
    ("wording", "forbidden_phrases"),
}


def _dir(data_dir: str | Path) -> Path:
    return Path(data_dir) / "profile"


def _validate(data: Any) -> Profile:
    try:
        profile = Profile.model_validate(data)
        for name, override in profile.projects.items():
            _merge(Profile().model_dump(exclude={"projects"}), override, f"课题 {name}", {})
    except ValidationError as exc:
        first = exc.errors()[0]
        raise ProfileError(f"{'.'.join(map(str, first['loc']))}：{first['msg']}") from exc
    unknown = set(profile.boundary.disabled_channels) - {"c1", "c2"}
    if unknown:
        raise ProfileError(f"通道只有 c1、c2，不认识：{'、'.join(sorted(unknown))}")
    return profile


def load(data_dir: str | Path) -> Profile:
    """每次都读文件，手改原始文件同样立即生效；文件坏了直接报错，不静默退回默认。"""
    path = _dir(data_dir) / "profile.json"
    if not path.is_file():
        return Profile()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ProfileError(f"偏好档案不是合法 JSON（第 {exc.lineno} 行）：{path}") from exc
    return _validate(data)


def _text(profile: Profile) -> str:
    return json.dumps(profile.model_dump(), ensure_ascii=False, indent=2) + "\n"


def versions(data_dir: str | Path) -> list[dict[str, Any]]:
    out = []
    for path in sorted((_dir(data_dir) / "history").glob("*.json"), reverse=True):
        saved = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        out.append({"version": int(path.stem), "saved_at": saved.isoformat(timespec="seconds")})
    return out


def save(data_dir: str | Path, data: Any) -> dict[str, Any]:
    text = _text(_validate(data))
    history = _dir(data_dir) / "history"
    history.mkdir(parents=True, exist_ok=True)
    number = max((v["version"] for v in versions(data_dir)), default=0) + 1
    (history / f"{number:05d}.json").write_text(text, encoding="utf-8")
    (_dir(data_dir) / "profile.json").write_text(text, encoding="utf-8")
    return {"version": number}


def _read_version(data_dir: str | Path, number: int) -> str:
    path = _dir(data_dir) / "history" / f"{number:05d}.json"
    if not path.is_file():
        raise ProfileError(f"没有第 {number} 版")
    return path.read_text(encoding="utf-8")


def diff(data_dir: str | Path, old: int, new: int) -> str:
    return "".join(
        difflib.unified_diff(
            _read_version(data_dir, old).splitlines(True),
            _read_version(data_dir, new).splitlines(True),
            f"第{old}版",
            f"第{new}版",
        )
    )


def rollback(data_dir: str | Path, number: int) -> dict[str, Any]:
    """回滚也记为新版本，历史不丢。"""
    return save(data_dir, json.loads(_read_version(data_dir, number)))


def _merge(base: dict, override: dict, layer: str, sources: dict[str, str]) -> dict:
    out = json.loads(json.dumps(base))
    for section, values in (override or {}).items():
        if section not in out or not isinstance(values, dict):
            raise ProfileError(f"{layer}：没有分区“{section}”")
        for key, value in values.items():
            if key not in out[section]:
                raise ProfileError(f"{layer}：{section} 没有字段“{key}”")
            if (section, key) in HARD_LISTS:
                value = list(dict.fromkeys([*out[section][key], *value]))
            if value != out[section][key]:
                sources[f"{section}.{key}"] = layer
            out[section][key] = value
    try:
        Profile.model_validate(out)
    except ValidationError as exc:
        raise ProfileError(f"{layer}：{exc.errors()[0]['msg']}") from exc
    return out


def snapshot_hash(values: dict) -> str:
    """实际参数的快照哈希；课题覆盖表本身不算（已叠加进各项）。"""
    used = {k: v for k, v in values.items() if k != "projects"}
    canonical = json.dumps(used, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def resolve(data_dir: str | Path, project: str = "", run: dict | None = None) -> dict[str, Any]:
    """叠加四层，返回实际参数、每个改动来自哪一层、快照哈希。"""
    author = load(data_dir)
    sources: dict[str, str] = {}
    values = Profile().model_dump(exclude={"projects"})
    values = _merge(values, author.model_dump(exclude={"projects"}), "作者", sources)
    if project in author.projects:
        values = _merge(values, author.projects[project], f"课题 {project}", sources)
    if run:
        values = _merge(values, run, "本次", sources)
    return {"values": values, "sources": sources, "hash": snapshot_hash(values)}


# —— 注入点 ——

_FLAGS = {
    "bulk_rnaseq": ("alpha",),
    "microbiome_16s": ("alpha", "alpha_da", "permutations", "seed"),
    "amplicon": ("alpha", "alpha_da", "permutations", "seed"),
    "metabolomics": ("alpha", "seed", "impute", "normalize"),
}


def analysis_args(values: dict, modality: str, extra_args: list[str]) -> list[str]:
    """把偏好变成命令行参数；调用方已经写明的参数优先。"""
    args: list[str] = []
    for key in _FLAGS.get(modality, ()):
        flag = "--" + key.replace("_", "-")
        value = values["analysis"][key]
        if value is not None and flag not in extra_args:
            args += [flag, str(value)]
    return args + list(extra_args)


def check_wording(values: dict, text: str) -> None:
    hits = [p for p in values["wording"]["forbidden_phrases"] if p and p in text]
    if hits:
        raise ProfileError(f"段落含有禁用措辞：{'、'.join(hits)}。请改偏好档案或固定句子")


def is_protected(values: dict, path: str | Path) -> bool:
    """按解析后的真实路径判断，软链接和 .. 绕不过去；大小写不敏感（macOS 默认卷）。"""
    target = str(Path(path).expanduser().resolve()).casefold()
    for raw in values["boundary"]["protected_paths"]:
        if not raw.strip():
            continue
        root = str(Path(raw).expanduser().resolve()).casefold().rstrip("/")
        if target == root or target.startswith(root + "/"):
            return True
    return False


def require_exportable(values: dict, paths: list[str | Path]) -> None:
    blocked = [str(p) for p in paths if is_protected(values, p)]
    if blocked:
        raise ProfileError(f"受保护目录里的内容不能打包导出（{len(blocked)} 项）：{blocked[0]}")


def require_channel(values: dict, channel: str) -> None:
    if channel in values["boundary"]["disabled_channels"]:
        raise ProfileError(f"偏好档案禁用了通道 {channel}")

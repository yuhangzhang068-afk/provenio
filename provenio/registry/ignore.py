"""扫描忽略规则：默认忽略 + 根目录 `.studioignore`（gitignore 风格，标准库实现）。"""

from __future__ import annotations

import fnmatch
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_IGNORE = [
    ".git",
    ".studioignore",
    ".venv",
    ".rlib",
    "node_modules",
    "__pycache__",
    "*.hpp",
    ".DS_Store",
    "._*",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    ".cache",
    ".studio",
    ".ipynb_checkpoints",
]


@dataclass
class Rule:
    pattern: str
    negated: bool = False
    dir_only: bool = False
    anchored: bool = False


@dataclass
class IgnoreRules:
    rules: list[Rule] = field(default_factory=list)

    def add_pattern(self, raw: str) -> None:
        line = raw.strip()
        if not line or line.startswith("#"):
            return
        negated = line.startswith("!")
        if negated:
            line = line[1:].strip()
        if not line:
            return
        dir_only = line.endswith("/")
        if dir_only:
            line = line.rstrip("/")
        anchored = line.startswith("/")
        if anchored:
            line = line.lstrip("/")
        if not line:
            return
        self.rules.append(
            Rule(pattern=line, negated=negated, dir_only=dir_only, anchored=anchored)
        )

    @classmethod
    def from_lines(cls, lines: list[str], defaults: bool = True) -> IgnoreRules:
        rules = cls()
        if defaults:
            for pattern in DEFAULT_IGNORE:
                rules.add_pattern(pattern)
        for line in lines:
            rules.add_pattern(line)
        return rules

    @classmethod
    def from_root(cls, root: Path, defaults: bool = True) -> IgnoreRules:
        ignore_file = root / ".studioignore"
        lines: list[str] = []
        if ignore_file.is_file():
            try:
                lines = ignore_file.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
        return cls.from_lines(lines, defaults=defaults)

    @staticmethod
    def _match_rule(rule: Rule, rel: str, is_dir: bool) -> bool:
        parts = rel.split("/")
        pattern = rule.pattern
        if "/" in pattern or rule.anchored:
            if rule.dir_only:
                candidate_ok = is_dir
            else:
                candidate_ok = True
            if not candidate_ok and not any(parts[:-1]):
                return False
            matched = fnmatch.fnmatchcase(rel, pattern) or fnmatch.fnmatchcase(
                rel, pattern + "/*"
            )
            if rule.anchored:
                matched = fnmatch.fnmatchcase(rel, pattern) or (
                    rel.startswith(pattern + "/") and (rule.dir_only or True)
                )
            return matched
        if rule.dir_only:
            dir_parts = parts if is_dir else parts[:-1]
            return any(fnmatch.fnmatchcase(part, pattern) for part in dir_parts)
        return any(fnmatch.fnmatchcase(part, pattern) for part in parts)

    def is_ignored(self, rel_path: str, is_dir: bool = False) -> bool:
        rel = rel_path.replace("\\", "/").strip("/")
        if not rel:
            return False
        ignored = False
        for rule in self.rules:
            if self._match_rule(rule, rel, is_dir):
                ignored = not rule.negated
        return ignored

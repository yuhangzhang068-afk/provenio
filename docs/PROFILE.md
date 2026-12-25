# 个人偏好档案

“科研之家 → 偏好”页编辑，或直接改 `<数据目录>/profile/profile.json`（应用的数据目录是 `~/Library/Application Support/Provenio/data`）。改完下一次操作即生效，不用重启；在页面保存的每一版都留在 `profile/history/`，可比对、回滚。手改文件不自动留版。

## 优先级

系统默认 → 作者档案 → 课题覆盖（`projects`）→ 单次运行。后者覆盖前者。三项是硬规则，下层只能追加、不能删减：`boundary.protected_paths`、`boundary.disabled_channels`、`wording.forbidden_phrases`。

课题按数据所在文件夹名匹配。

## 字段与生效处

| 字段 | 作用 |
|---|---|
| `analysis.alpha / alpha_da / permutations / seed / impute / normalize` | 传给 OmicsFlow；空值用各分析自带默认 |
| `answering.min_relevance / max_results` | 查找结果的取舍（相关度只在重排模型可用时生效） |
| `wording.forbidden_phrases` | 段落出现这些词即不给出，也不能导出 |
| `wording.note_unverified / closing_sentence` | 结果段落末尾 |
| `boundary.protected_paths` | 这些目录的内容不能打包导出，也不送任何生成通道 |
| `boundary.disabled_channels` | 禁用 `c1`（本机小模型）或 `c2`（自配接口） |
| `scanning.skip_dirs / project_names` | 放入文件夹时跳过哪些子目录、目录名对应什么课题 |

每次分析把实际参数和档案快照哈希记进运行记录；导出包的 `manifest.json` 带同一哈希。

## 示例（虚构取值）

```json
{
  "analysis": {"alpha": 0.01},
  "wording": {"forbidden_phrases": ["证明了", "首次发现"]},
  "boundary": {"protected_paths": ["~/研究/未发表"]},
  "projects": {"预实验": {"analysis": {"alpha": 0.1}}}
}
```

没有档案文件时一切用默认值，交接给别人时不带任何个人取值。图表样式沿用 OmicsFlow 默认。

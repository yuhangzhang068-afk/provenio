# 溯源接口（给 OmicsFlow 或任何分析脚本调用）

一个文件 `provenio/lineage.py`，只用标准库，Python 3.11+ 直接运行，不需要装本项目、不联网、只读源文件与结果文件。

```bash
python /路径/provenio/provenio/lineage.py record --package 结果目录 --input 源目录或文件 --param alpha=0.05
python /路径/provenio/provenio/lineage.py verify --package 结果目录
python /路径/provenio/provenio/lineage.py trace --package 结果目录 0.0123
```

输出都是 JSON。退出码：0 正常；1 有改动或没找到；2 用法错误或没有记录。

| 命令 | 什么时候调 | 返回 |
|---|---|---|
| `record` | 分析成功结束后一次 | 登记的源文件数、结果文件数；写 `结果目录/provenio_lineage.json` |
| `verify` | 引用结果前 | `ok`、`changed_inputs`、`changed_outputs`（改过或缺失；新增文件不算） |
| `trace 数字` | 回查报告里的某个数 | 命中的结果文件、行号、列名、行首标识、原单元格；同时给源文件哈希、参数、记录时间和 `verify` 结果 |

匹配规则：带小数或科学计数法的数按给出的位数四舍五入比较（`0.012` 能找到 `0.012345`）；整数要求相等。最多返回 50 处，超过时 `truncated` 为 true。

适用范围：
- 查询文本结果（tsv、csv、txt、md、json、yaml、html）。
- 命中给出数值出现的位置，由调用方按行列判断含义；结论核对可配合 agent-crosscheck。
- 记录使用本机绝对路径。

Python 内调用同名函数：`record(package, inputs, params)`、`verify(package)`、`trace(package, "0.0123")`。

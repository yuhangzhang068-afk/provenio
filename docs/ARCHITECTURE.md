# 架构

```
web/（React + Vite） ── HTTP（仅 127.0.0.1） ── provenio/api（FastAPI）
                                                   ├─ provenio/registry   SQLite 档案库与迁移
                                                   ├─ provenio/adapters   表格、图、稿件、外部工具适配
                                                   └─ provenio/lineage.py 标准库溯源（可单独用）
trustchain/ 与 r/：数字核对内核
```

分层依赖由 `lint-imports` 检查，单文件行数由 `scripts/check_filesize.py` 检查。

## 可选部件

| 部件 | 作用 | 基础模式 |
|---|---|---|
| OmicsFlow | 组学分析 | 索引、查找、打包照常 |
| sentence-transformers 与 bge-m3、bge-reranker-v2-m3 | 语义检索、重排、知识库与问答 | 按词查找 |
| agent-crosscheck | 问答引文核查 | 给出检索片段 |

接口清单见 `docs/openapi.json`；给智能体的只读接口描述见 `docs/mcp/provenio_readonly_mcp.json`。

## 主要页面

`#/home` 科研之家；`#/registry` 数据登记簿；`#/check/numbers` 稿件数字溯源；`#/check/versions` 版本裁决；`#/lineage` 血缘图；`#/ledger` 决策账本；`#/researchhub` 研究目录台账。

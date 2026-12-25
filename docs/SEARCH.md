# 检索

## 顺序

1. 文件名与课题名匹配，新版在前。
2. 表头逐词匹配（中文领域词会扩展成常见英文列名，如“体重”→ weight）。
3. 正文：有语义模型时做向量召回和重排；没有时要求查询词全部出现。

结果给出文件、位置和原文片段。

## 启用语义检索

```bash
.venv/bin/python -m pip install sentence-transformers
```

自行下载 `BAAI/bge-m3`（放进 Hugging Face 缓存）和 `BAAI/bge-reranker-v2-m3`（放到 `~/.cache/provenio/models/bge-reranker-v2-m3`，或用 `PROVENIO_RERANK_DIR` 指定）。两者合计约数 GB；程序从本机缓存加载。

启用后把已有文件重新放入一次，即可参与语义检索。

## 测量

合成中文题库（Apple Silicon，两个模型启用）：125 道可答题首位命中 93、前三命中 99；32 道库外问题拒答 31。

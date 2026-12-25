# 上手

## 演示

`bash scripts/demo.sh`。端口用 `PORT=9000 bash scripts/demo.sh` 改；指定解释器用 `PYTHON=python3.13`。演示数据在 `.local_data/demo/`，每次启动重建。

## 日常使用

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e .
(cd web && npm ci && npm run build)
.venv/bin/python -m provenio.desktop          # 原生窗口（macOS）
.venv/bin/python -m provenio.desktop --serve --port 8790   # 只起网页服务
```

macOS 上 `python scripts/make_app.py` 生成可双击的 `build/科研之家.app`（启动器，仓库挪位置后重新生成）。

数据写在 `~/Library/Application Support/Provenio/`，可用 `--data` 另指。

## 三步用法

1. “放进来”：选课题文件夹。
2. “查找”：输文件名、表头或正文里的词；多个词用空格分开，全部出现才算命中。
3. “出结果 / 书架”：接入 OmicsFlow 后可直接分析，结果带来源、参数和时间。

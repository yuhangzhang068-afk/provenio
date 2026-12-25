# 科研之家（Provenio）

给做实验和数据分析的研究者用的本地科研工作台：把课题文件夹拖进来，找得到文件，也说得清每个结果的来历。

![查找界面（示例数据）](docs/screenshots/find.png)

版本 0.2.0 · 2026-12-25 · [版本说明](CHANGELOG.md)

## 怎么打开

需要 Python 3.12+ 和 Node.js 20.19+（首次运行联网安装依赖，只装在项目目录内）：

```bash
bash scripts/demo.sh
```

打开终端给出的地址（默认 <http://127.0.0.1:8790/#/home/find>），试着查 `growth_figure`、`体重`、`高脂饲料`。

## 能做什么

| 功能 | 说明 |
|---|---|
| 放进来 | 表格（xlsx / csv / tsv）、图片、PDF、docx；原文件只读 |
| 找回来 | 按文件名、课题名、表头、正文；多个版本自动归组并标出最新版 |
| 出结果 | 接入 OmicsFlow 运行 bulk RNA-seq、16S、代谢组分析 |
| 追来源 | 记录输入与输出文件哈希、参数和时间；内容改动后自动标出 |
| 带走 | 按课题或结果打包，清单逐个文件附 SHA-256 |
| 个人习惯 | 分层偏好档案：默认 < 个人 < 课题 < 单次，可比对、回滚 |

另有数据登记簿、稿件数字溯源、版本裁决、决策账本和只读智能体接口。

| 放进来（示例数据） | 偏好档案 |
|---|---|
| ![放进来](docs/screenshots/add.png) | ![偏好档案](docs/screenshots/prefs.png) |

## 技术亮点

- 本地优先：SQLite + FastAPI + React，服务只监听本机。
- 可选的本地语义检索与重排（bge-m3、bge-reranker-v2-m3），见 [检索](docs/SEARCH.md)。
- `provenio/lineage.py`：只用标准库的溯源接口，任何分析脚本都能调用，见 [接口说明](docs/LINEAGE_API.md)。
- 分层架构与单文件行数由检查脚本约束；`make check` 一条命令跑静态检查与测试。

## 已通过的检查

- `make check`：代码规范、分层依赖、文件行数、仓库卫生，270 项测试通过。
- `bash scripts/demo.sh`：从干净克隆装依赖、构建并启动，三个示例查询命中。
- 合成中文题库（两个模型启用）：125 道可答题首位命中 93、前三命中 99；32 道库外问题拒答 31。

## 后续方向

- 支持 markdown、txt 直接放入。
- 溯源查询扩展到 xlsx 和 PDF 内的数字。
- 按使用反馈调整检索相关度；更大目录的增量扫描。
- Windows、Linux 桌面外壳。

## 文档

[上手](docs/QUICKSTART.md) · [架构](docs/ARCHITECTURE.md) · [检索](docs/SEARCH.md) · [目录扫描](docs/SCAN_RULES.md) · [溯源接口](docs/LINEAGE_API.md) · [偏好档案](docs/PROFILE.md) · [数据与安全](docs/DATA_SAFETY.md)

字体 IBM Plex Mono、Noto Sans SC、Noto Serif SC 按 SIL OFL 1.1 使用，见 [许可与来源](docs/design/fonts/LICENSE.md)。

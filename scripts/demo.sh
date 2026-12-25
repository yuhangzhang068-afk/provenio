#!/usr/bin/env bash
# 一条命令打开演示：装依赖（仅项目内 .venv 与 web/node_modules）→ 构建界面 → 生成合成数据 → 启动。
set -euo pipefail
cd "$(dirname "$0")/.."
PORT="${PORT:-8790}"
PY="${PYTHON:-$(command -v python3.13 || command -v python3.12 || command -v python3)}"

"$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' || { echo "需要 Python 3.12 或更新版本" >&2; exit 1; }
command -v npm >/dev/null || { echo "需要 Node.js 20 或更新版本（含 npm）" >&2; exit 1; }
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install -q -e .
[ -d web/node_modules ] || (cd web && npm ci --no-audit --no-fund)
(cd web && npm run build)
rm -rf .local_data/demo
.venv/bin/python scripts/demo_data.py .local_data/demo
echo "打开 http://127.0.0.1:${PORT}/#/home/find （按 Ctrl+C 停止）"
exec .venv/bin/python -m provenio.desktop --serve --data .local_data/demo/library --port "$PORT"

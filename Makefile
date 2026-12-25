# Provenio 工程门禁。`make check` 退出码为 0 才算通过。
# 依赖只装在项目内 .venv/；不改全局环境。

PYTHON ?= .venv/bin/python
VENV_BIN ?= .venv/bin

.PHONY: check lint imports filesize hygiene test test-golden coverage

# 全部门禁：静态检查 → 分层依赖 → 文件行数 → 测试
check: lint imports filesize hygiene test

lint:
	$(PYTHON) -m ruff check .

imports:
	$(VENV_BIN)/lint-imports

filesize:
	$(PYTHON) scripts/check_filesize.py

hygiene:
	$(PYTHON) scripts/check_repo_hygiene.py

# 单元与契约测试，只用合成数据
test:
	$(PYTHON) -m pytest -q

# 覆盖率门槛：≥80%
coverage:
	$(PYTHON) -m coverage run --source=provenio -m pytest -q
	$(PYTHON) -m coverage report --precision=2 --fail-under=80

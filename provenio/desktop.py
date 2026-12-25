"""科研之家桌面外壳：本机接口 + 现有前端放进原生窗口（pywebview）。

数据默认写在 ~/Library/Application Support/Provenio/，不进仓库。
`--serve` 只起本机服务不开窗口（验收与截图用）。
"""

from __future__ import annotations

import argparse
import logging
import socket
import threading
import time
from pathlib import Path

import uvicorn
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from provenio.api import home_ops
from provenio.api.web.app import create_app
from provenio.registry.migrations import init_db

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "web" / "dist"
SUPPORT = Path.home() / "Library" / "Application Support" / "Provenio"


def build_app(data_root: Path):
    if not (DIST / "index.html").is_file():
        raise SystemExit("缺少前端构建产物：先在 web/ 里运行 npm run build")
    data_root.mkdir(parents=True, exist_ok=True)
    # 先建表：后台索引线程可能早于第一次接口请求
    init_db(data_root / "home.db").close()
    app = create_app(data_root / "home.db", data_dir=data_root / "data")
    # 只认本机地址，挡住把外部域名解析到 127.0.0.1 的网页
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
    app.mount("/", StaticFiles(directory=DIST, html=True), name="web")
    return app


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _open_window(url: str, db_path: str) -> None:
    import webview
    from webview.dom import DOMEventHandler

    def index_later() -> None:
        threading.Thread(target=home_ops.index_pending, args=(db_path,), daemon=True).start()

    class Bridge:
        def pick(self, kind: str) -> list[str]:
            dialog = webview.FileDialog.FOLDER if kind == "folder" else webview.FileDialog.OPEN
            chosen = window.create_file_dialog(dialog, allow_multiple=True)
            return [str(p) for p in chosen or []]

    def on_drop(event) -> None:
        files = event.get("dataTransfer", {}).get("files", [])
        paths = [f["pywebviewFullPath"] for f in files if f.get("pywebviewFullPath")]
        if not paths:
            return
        conn = home_ops.connect(db_path)
        try:
            home_ops.add_paths(conn, paths)
        except home_ops.HomeError as exc:
            logging.getLogger(__name__).warning("拖入失败：%s", exc)
        finally:
            conn.close()
        index_later()
        window.evaluate_js("window.dispatchEvent(new Event('home:changed'))")

    def bind() -> None:
        events = window.dom.document.events
        events.dragover += DOMEventHandler(lambda _e: None, True, True, debounce=200)
        events.drop += DOMEventHandler(on_drop, True, True)

    webview.settings["ALLOW_DOWNLOADS"] = True
    window = webview.create_window("科研之家", url, js_api=Bridge(), width=1100, height=780)
    window.events.loaded += bind
    index_later()  # 续上次没整理完的
    webview.start()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=SUPPORT)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--serve", action="store_true")
    args = parser.parse_args()
    app = build_app(args.data)
    port = args.port or _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    if args.serve:
        uvicorn.Server(config).run()
        return
    server = uvicorn.Server(config)
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.05)
    _open_window(f"http://127.0.0.1:{port}/#/home/add", str(args.data / "home.db"))
    server.should_exit = True


if __name__ == "__main__":
    main()

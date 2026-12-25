"""增量扫描的流式过程反馈（波次 B · B3）。

扫描在后台线程里跑，事件通过队列推给 SSE 订阅者；每一步都带文字说明，
超过 2 秒的步骤由界面负责显示进度（约定见 `docs/ARCHITECTURE.md`）。
"""

from __future__ import annotations

import queue
import threading
import time
from pathlib import Path
from typing import Any

from provenio.registry.migrations import connect
from provenio.registry.scan_config import scan_configured_roots

MAX_QUEUE = 200


class ScanManager:
    """单进程内的扫描任务管理：同一时间只允许一个扫描在跑。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []
        self._running = False
        self._last: dict[str, Any] | None = None

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    def status(self) -> dict[str, Any]:
        with self._lock:
            return {"running": self._running, "last": self._last}

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=MAX_QUEUE)
        with self._lock:
            self._subscribers.append(q)
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def _publish(self, event: dict[str, Any]) -> None:
        with self._lock:
            self._last = event
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass

    def start(
        self, db_path: str | Path, config_path: str | Path, *, force_cold: bool = False
    ) -> bool:
        """启动一次增量扫描；已有扫描在跑时返回 False。"""
        with self._lock:
            if self._running:
                return False
            self._running = True

        def worker() -> None:
            started = time.perf_counter()
            self._publish({"step": "start", "title": "读取扫描根配置", "done": False})
            conn = connect(db_path)
            try:
                summary = scan_configured_roots(
                    conn,
                    config_path,
                    force_cold=force_cold,
                    on_event=self._on_scan_event,
                )
            except Exception as exc:  # 扫描失败也要把状态推给界面
                self._publish(
                    {"step": "error", "title": "扫描失败", "detail": str(exc), "done": True}
                )
                with self._lock:
                    self._running = False
                return
            finally:
                conn.close()
            elapsed = round(time.perf_counter() - started, 3)
            self._publish(
                {
                    "step": "done",
                    "title": "扫描完成",
                    "detail": f"共 {elapsed} 秒",
                    "elapsed_s": elapsed,
                    "done": True,
                    "payload": summary,
                }
            )
            with self._lock:
                self._running = False

        threading.Thread(target=worker, name="provenio-scan", daemon=True).start()
        return True

    def _on_scan_event(self, event: dict[str, Any]) -> None:
        phase = event.get("phase")
        if phase == "start":
            mode = "热目录" if event.get("mode") == "hot" else "冷目录"
            self._publish(
                {
                    "step": "root",
                    "title": f"扫描{mode}",
                    "detail": f"{event.get('path')}（{event.get('reason')}）",
                    "done": False,
                }
            )
        elif phase == "done":
            root = event.get("root") or {}
            stats = root.get("stats") or {}
            self._publish(
                {
                    "step": "root",
                    "title": (
                        f"{root.get('mode')} 根"
                        f"{'完成' if root.get('action') == 'scan' else '跳过'}"
                    ),
                    "detail": (
                        f"新增 {stats.get('new', 0)}，变更 {stats.get('changed', 0)}，"
                        f"未变 {stats.get('unchanged', 0)}，移除 {stats.get('removed', 0)}"
                        if stats
                        else str(root.get("reason", ""))
                    ),
                    "elapsed_s": root.get("elapsed_s"),
                    "done": True,
                }
            )


MANAGER = ScanManager()

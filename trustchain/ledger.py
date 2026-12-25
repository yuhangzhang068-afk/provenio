"""分析账本：只追加、带哈希链、可校验的 SQLite 事件日志。

每一条事件的哈希包含前一条的哈希。改动或删除任何一条，后面所有哈希都对不上，verify() 会指出
第一处被破坏的位置。账本记录“做了什么、何时、用什么数据与参数”，并区分“预设”和“探索”：
只有在看到结局之前登记的假设才能标预设，其余一律为探索，不能事后修改。
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from pathlib import Path

GENESIS = "0" * 64


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def file_sha256(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class Ledger:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("""CREATE TABLE IF NOT EXISTS events(
            id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, kind TEXT NOT NULL,
            payload TEXT NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL)""")
        self.db.commit()

    # ---- 写 ----
    def _last_hash(self) -> str:
        row = self.db.execute("SELECT hash FROM events ORDER BY id DESC LIMIT 1").fetchone()
        return row[0] if row else GENESIS

    def append(self, kind: str, payload: dict, ts: float | None = None) -> str:
        ts = time.time() if ts is None else ts
        prev = self._last_hash()
        body = _canon(payload)
        digest = hashlib.sha256(f"{prev}|{ts!r}|{kind}|{body}".encode()).hexdigest()
        self.db.execute(
            "INSERT INTO events(ts,kind,payload,prev_hash,hash) VALUES(?,?,?,?,?)",
            (ts, kind, body, prev, digest),
        )
        self.db.commit()
        return digest

    def preregister(self, hypotheses: list[dict], note: str = "") -> str:
        """在看结局之前登记假设与多重检验家族。登记之后才产生的分析，才允许标“预设”。"""
        return self.append("preregister", {"hypotheses": hypotheses, "note": note})

    # ---- 读 ----
    def events(self, kind: str | None = None) -> list[dict]:
        q = "SELECT id,ts,kind,payload,prev_hash,hash FROM events"
        args: tuple = ()
        if kind:
            q += " WHERE kind=?"
            args = (kind,)
        rows = self.db.execute(q + " ORDER BY id", args).fetchall()
        return [
            {
                "id": r[0],
                "ts": r[1],
                "kind": r[2],
                "payload": json.loads(r[3]),
                "prev_hash": r[4],
                "hash": r[5],
            }
            for r in rows
        ]

    def is_preregistered(self, hypothesis_id: str, before_ts: float | None = None) -> bool:
        for e in self.events("preregister"):
            if before_ts is not None and e["ts"] >= before_ts:
                continue
            if any(h.get("id") == hypothesis_id for h in e["payload"].get("hypotheses", [])):
                return True
        return False

    def test_counts(self) -> dict:
        """真实的检验计数：假设数（一个假设可有多个口径）与口径总数。用于诚实的多重校正家族。"""
        hyp, specs = set(), 0
        for e in self.events("arbitrate"):
            hyp.add(e["payload"]["hypothesis_id"])
            specs += len(e["payload"]["models"])
        return {"hypotheses": len(hyp), "specifications": specs}

    def verify(self) -> tuple[bool, int | None]:
        """重新计算整条哈希链。返回 (是否完好, 第一处被破坏的事件 id)。"""
        prev = GENESIS
        for r in self.db.execute(
            "SELECT id,ts,kind,payload,prev_hash,hash FROM events ORDER BY id"
        ):
            id_, ts, kind, body, prev_hash, digest = r
            expect = hashlib.sha256(f"{prev}|{ts!r}|{kind}|{body}".encode()).hexdigest()
            if prev_hash != prev or digest != expect:
                return False, id_
            prev = digest
        return True, None

    def close(self):
        self.db.close()

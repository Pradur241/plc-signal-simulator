"""SQLite 事件归档：seq 单调续写、文本降级、参数化写入、保留清理不重置序号。

设计边界：
- 不依赖 engine / server，可独立使用与测试。
- 现有 ``/api/status`` 的内存日志契约保持不变，本模块只做旁路归档。
- 富字段缺失时从原始文本推断，并用 derived_mask 标记不可靠维度。
"""

from __future__ import annotations

import os
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
DEFAULT_DB_PATH = Path.home() / "SignalForge" / "events.db"
DEFAULT_MAX_ROWS = 5000
DEFAULT_MAX_DAYS = 30
DEFAULT_MAX_BYTES = 64 * 1024 * 1024

LEVELS = ("INFO", "ACTION", "WARN", "ERROR")
TAGS = ("DRIVER", "ACTION", "RULE", "BATCH", "PARSER", "CONFIG", "PROBE", "SYSTEM", "UNKNOWN")
SOURCES = ("ENGINE", "DRIVER", "PROBE", "AUTO", "BATCH", "PARSER", "API", "UI", "UNKNOWN")

# derived_mask 位：0=level 1=tag 2=source 3=target 4=detail
MASK_LEVEL = 1 << 0
MASK_TAG = 1 << 1
MASK_SOURCE = 1 << 2
MASK_TARGET = 1 << 3
MASK_DETAIL = 1 << 4

DDL = """
CREATE TABLE IF NOT EXISTS events (
  id           INTEGER PRIMARY KEY,
  seq          INTEGER NOT NULL UNIQUE,
  ts           TEXT NOT NULL,
  level        TEXT NOT NULL DEFAULT 'INFO',
  tag          TEXT NOT NULL DEFAULT 'UNKNOWN',
  source       TEXT NOT NULL DEFAULT 'UNKNOWN',
  target       TEXT,
  detail       TEXT,
  raw_text     TEXT NOT NULL,
  derived_mask INTEGER NOT NULL DEFAULT 0,
  session_id   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_seq ON events(seq);
CREATE INDEX IF NOT EXISTS idx_events_ts ON events(ts);
CREATE INDEX IF NOT EXISTS idx_events_level ON events(level);
CREATE INDEX IF NOT EXISTS idx_events_tag ON events(tag);
CREATE INDEX IF NOT EXISTS idx_events_source ON events(source);
"""

_INFER_RULES: tuple[tuple[re.Pattern[str], str, str, str], ...] = (
    # 「失败 0」是成功结果，避免把批量成功误判为 ERROR。
    (re.compile(r"失败(?!\s*0\b)|错误|异常|已被占用|拒绝|回滚", re.I), "ERROR", "DRIVER", "DRIVER"),
    (re.compile(r"过期|待确认|未应用|警告|超时", re.I), "WARN", "CONFIG", "UI"),
    (re.compile(r"原子写入|批量注入|batch_set", re.I), "ACTION", "BATCH", "BATCH"),
    (re.compile(r"AUTO|自动|规则", re.I), "ACTION", "RULE", "AUTO"),
    (re.compile(r"报文|解析帧|回写|frame", re.I), "ACTION", "PARSER", "PARSER"),
    (re.compile(r"\[action\]|\s(?:→|->|=)\s|写入|置\s*[01]|已删除|启用", re.I), "ACTION", "ACTION", "UI"),
    (re.compile(r"已连接|探测|客户端|probe", re.I), "INFO", "PROBE", "PROBE"),
    (re.compile(r"配置|端口|参数", re.I), "INFO", "CONFIG", "UI"),
    (re.compile(r"已启动|从站|server", re.I), "INFO", "DRIVER", "DRIVER"),
)
_ADDR_RE = re.compile(
    r"\b([IQMB]\d+\.\d+|DB\d+(?:\.DBX)?\d+\.\d+|(?:COIL|DI|HR|IR)\d+)\b", re.I
)


_BRACKET_SOURCE = re.compile(r"^\[(\w+)\]")


def infer_fields(text: str) -> dict[str, Any]:
    """从日志文本推断富字段；返回 (字段, 推断掩码) 由 append 使用。"""
    level, tag, source = "INFO", "UNKNOWN", "ENGINE"
    prefix = _BRACKET_SOURCE.match(text)
    prefix_source = prefix.group(1).upper() if prefix else ""
    for pattern, lv, tg, sc in _INFER_RULES:
        if pattern.search(text):
            level, tag, source = lv, tg, sc
            break
    if prefix_source in SOURCES:
        source = prefix_source
    m = _ADDR_RE.search(text)
    target = m.group(1) if m else None
    mask = MASK_LEVEL | MASK_TAG | MASK_SOURCE | MASK_DETAIL
    if target:
        mask |= MASK_TARGET
    return {
        "level": level,
        "tag": tag,
        "source": source,
        "target": target,
        "detail": text,
        "derived_mask": mask,
    }


class NullEventStore:
    """未启用归档时的空实现，保持 ApiServer 调用点一致。"""

    seq = 0
    fail_count = 0

    def append(self, text: str, **fields: Any) -> int:
        return -1

    def query(self, **kwargs: Any) -> dict[str, Any]:
        return {"ok": False, "error": "归档未启用", "events": [], "total": 0,
                "page": 1, "page_size": 25, "pages": 1}

    def stats(self) -> dict[str, Any]:
        return {"ok": False, "error": "归档未启用"}

    def close(self) -> None:
        return None


class EventStore:
    """线程安全的 SQLite 事件归档，失败不影响调用方。"""

    def __init__(
        self,
        db_path: str | Path | None = None,
        *,
        session_id: str = "",
        max_rows: int = DEFAULT_MAX_ROWS,
        max_days: int = DEFAULT_MAX_DAYS,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        raw = db_path if db_path is not None else (
            os.environ.get("SIGNALFORGE_EVENT_DB") or os.environ.get("S7SIM_EVENT_DB")
        )
        self.path = Path(raw) if raw else DEFAULT_DB_PATH
        self.session_id = session_id or datetime.now().strftime("%Y%m%d%H%M%S")
        self.max_rows = max(1, int(max_rows))
        self.max_days = max(1, int(max_days))
        self.max_bytes = max(1, int(max_bytes))
        self._lock = threading.RLock()
        self._conn: sqlite3.Connection | None = None
        self._seq = 0
        self.fail_count = 0
        self._writes_since_retain = 0
        self._open()

    def _open(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=2.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA busy_timeout=2000")
        conn.executescript(DDL)
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        if version < SCHEMA_VERSION:
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        row = conn.execute("SELECT MAX(seq) AS s FROM events").fetchone()
        self._seq = int(row["s"] or 0)
        conn.commit()
        self._conn = conn

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    @property
    def seq(self) -> int:
        with self._lock:
            return self._seq

    def append(self, text: str, **fields: Any) -> int:
        """追加一条事件；seq 与内存环形独立，返回新序号。失败返回 -1。"""
        raw_text = str(text or "")
        inferred = infer_fields(raw_text)
        mask = int(fields.get("derived_mask", 0))
        payload: dict[str, Any] = dict(inferred)
        for key in ("level", "tag", "source", "target", "detail"):
            if fields.get(key) is not None:
                payload[key] = fields[key]
                bit = {"level": MASK_LEVEL, "tag": MASK_TAG, "source": MASK_SOURCE,
                       "target": MASK_TARGET, "detail": MASK_DETAIL}[key]
                mask &= ~bit
        if "derived_mask" in fields:
            mask = int(fields["derived_mask"])
        payload["derived_mask"] = mask

        with self._lock:
            if self._conn is None:
                self.fail_count += 1
                return -1
            self._seq += 1
            seq = self._seq
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            try:
                self._conn.execute(
                    "INSERT INTO events (seq,ts,level,tag,source,target,detail,raw_text,"
                    "derived_mask,session_id) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (seq, ts, payload["level"], payload["tag"], payload["source"],
                     payload["target"], payload["detail"], raw_text,
                     payload["derived_mask"], str(fields.get("session_id") or self.session_id)),
                )
                self._conn.commit()
                self._writes_since_retain += 1
                if self._writes_since_retain >= 50:
                    self._writes_since_retain = 0
                    self._retain_locked()
            except Exception:
                self.fail_count += 1
                self._seq -= 1
                return -1
            return seq

    def _retain_locked(self) -> None:
        """保留清理：只删旧行，不回退 seq。"""
        try:
            cutoff = (datetime.now() - timedelta(days=self.max_days)).strftime("%Y-%m-%d %H:%M:%S")
            self._conn.execute("DELETE FROM events WHERE ts < ?", (cutoff,))
            count = self._conn.execute("SELECT COUNT(*) AS n FROM events").fetchone()["n"]
            if count > self.max_rows:
                self._conn.execute(
                    "DELETE FROM events WHERE id IN (SELECT id FROM events ORDER BY id LIMIT ?)",
                    (count - self.max_rows,),
                )
            try:
                size = self.path.stat().st_size
            except OSError:
                size = 0
            if size > self.max_bytes:
                self._conn.execute(
                    "DELETE FROM events WHERE id IN (SELECT id FROM events ORDER BY id LIMIT 200)"
                )
            self._conn.commit()
        except Exception:
            self.fail_count += 1

    def query(
        self,
        *,
        level: str = "all",
        tag: str = "all",
        source: str = "all",
        date_from: str = "",
        date_to: str = "",
        q: str = "",
        page: int = 1,
        page_size: int = 25,
    ) -> dict[str, Any]:
        where: list[str] = []
        args: list[Any] = []
        if level in LEVELS:
            where.append("level = ?")
            args.append(level)
        if tag in TAGS:
            where.append("tag = ?")
            args.append(tag)
        if source in SOURCES:
            where.append("source = ?")
            args.append(source)
        if date_from:
            where.append("substr(ts,1,10) >= ?")
            args.append(date_from)
        if date_to:
            where.append("substr(ts,1,10) <= ?")
            args.append(date_to)
        if q.strip():
            where.append("(raw_text LIKE ? OR detail LIKE ?)")
            like = f"%{q.strip()}%"
            args.extend((like, like))
        clause = " WHERE " + " AND ".join(where) if where else ""
        page = max(1, int(page))
        page_size = max(1, min(200, int(page_size)))

        with self._lock:
            if self._conn is None:
                return {"ok": False, "error": "归档未启用", "events": [], "total": 0,
                        "page": page, "page_size": page_size, "pages": 1}
            try:
                total = int(self._conn.execute(
                    "SELECT COUNT(*) AS n FROM events" + clause, args).fetchone()["n"])
                rows = self._conn.execute(
                    "SELECT * FROM events" + clause + " ORDER BY seq DESC LIMIT ? OFFSET ?",
                    args + [page_size, (page - 1) * page_size],
                ).fetchall()
                counts = {
                    row["level"]: row["n"]
                    for row in self._conn.execute(
                        "SELECT level, COUNT(*) AS n FROM events GROUP BY level")
                }
                events = [self._to_dict(r) for r in rows]
            except Exception as exc:
                return {"ok": False, "error": str(exc), "events": [], "total": 0,
                        "page": page, "page_size": page_size, "pages": 1}
        today = datetime.now().strftime("%Y-%m-%d")
        pages = max(1, (total + page_size - 1) // page_size)
        return {
            "ok": True,
            "events": events,
            "total": total,
            "page": page,
            "page_size": page_size,
            "pages": pages,
            "stats": {
                "total": total,
                "levels": {lv: int(counts.get(lv, 0)) for lv in LEVELS},
                "writes": int(counts.get("ACTION", 0)),
            },
            "today": today,
        }

    def stats(self) -> dict[str, Any]:
        with self._lock:
            if self._conn is None:
                return {"ok": False, "error": "归档未启用"}
            try:
                row = self._conn.execute(
                    "SELECT COUNT(*) AS total, "
                    "SUM(CASE WHEN substr(ts,1,10)=date('now','localtime') THEN 1 ELSE 0 END) AS today, "
                    "SUM(CASE WHEN level='ERROR' THEN 1 ELSE 0 END) AS errors, "
                    "SUM(CASE WHEN level='ACTION' THEN 1 ELSE 0 END) AS writes, "
                    "MIN(seq) AS min_seq, MAX(seq) AS max_seq FROM events"
                ).fetchone()
                counts = {r["level"]: r["n"] for r in self._conn.execute(
                    "SELECT level, COUNT(*) AS n FROM events GROUP BY level")}
                indexes = [r["name"] for r in self._conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='index' AND name LIKE 'idx_events_%' ORDER BY name")]
                version = self._conn.execute("PRAGMA user_version").fetchone()[0]
                try:
                    size = self.path.stat().st_size
                except OSError:
                    size = 0
            except Exception as exc:
                return {"ok": False, "error": str(exc)}
        return {
            "ok": True,
            "total": int(row["total"] or 0),
            "today": int(row["today"] or 0),
            "errors": int(row["errors"] or 0),
            "writes": int(row["writes"] or 0),
            "levels": {lv: int(counts.get(lv, 0)) for lv in LEVELS},
            "seq": int(row["max_seq"] or 0),
            "min_seq": int(row["min_seq"] or 0),
            "db": {
                "table": "events",
                "cols": 11,
                "pk": "id",
                "indexes": indexes,
                "wal": "ON",
                "retain": f"{self.max_rows} 条 · {self.max_days} 天 · {self.max_bytes // (1024 * 1024)} MB",
                "size_bytes": size,
                "version": int(version),
                "fail": self.fail_count,
                "path": str(self.path),
            },
        }

    @staticmethod
    def _to_dict(row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        item["time"] = item["ts"][11:19] if len(item["ts"]) >= 19 else item["ts"]
        return item

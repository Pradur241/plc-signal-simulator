"""HTTP API + 静态界面。路由通过 ROUTE_REGISTRY 注册，便于插件扩展。"""

from __future__ import annotations

import json
import sys
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.resources import files
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .engine import S7Engine
from .events_store import EventStore, NullEventStore
from .registry import ROUTE_REGISTRY, Route


def route(method: str, path: str):
    def decorator(fn):
        ROUTE_REGISTRY.register(f"{method} {path}", Route(method, path, fn))
        return fn
    return decorator


class ApiServer:
    def __init__(self, engine: S7Engine, host: str = "127.0.0.1", port: int = 8080,
                 index_path: Path | None = None, verbose: bool = False,
                 event_store: EventStore | None = None):
        self.engine = engine
        self.host = host
        self.port = port
        self.index_path = index_path
        self.verbose = verbose
        self._logs: list[dict[str, Any]] = []
        self._seq = 0
        self._lock = threading.RLock()
        self.events = event_store if event_store is not None else NullEventStore()
        engine.bus.subscribe("log", self._on_log)

    def _on_log(self, payload: dict[str, Any]) -> None:
        with self._lock:
            self._seq += 1
            self._logs.append(
                {
                    "seq": self._seq,
                    "time": datetime.now().strftime("%H:%M:%S"),
                    "text": payload.get("text", ""),
                }
            )
            if len(self._logs) > 300:
                del self._logs[: len(self._logs) - 300]
        # 归档为旁路：失败不影响内存日志与主控制流程
        self.events.append(payload.get("text", ""), **{
            k: v for k, v in payload.items() if k != "text"
        })

    def status(self, since: int = 0) -> dict[str, Any]:
        """完整状态；since>0 时日志只返回 seq 更大的增量，前端每 500ms 轮询可省去全量日志序列化。"""
        data = self.engine.status()
        with self._lock:
            data["log_seq"] = self._seq
            if since > 0 and since <= self._seq:
                data["logs"] = [item for item in self._logs if item["seq"] > since][-200:]
            else:
                # 首次拉取（since=0）或客户端 seq 超前（后端重启）时给最近 200 条，
                # 前端据此重建日志面板并重置 lastSeq。
                data["logs"] = list(self._logs[-200:])
        return data

    def index_bytes(self) -> bytes:
        if self.index_path:
            return Path(self.index_path).read_bytes()
        try:
            return files("s7sim").joinpath("web", "index.html").read_bytes()
        except (FileNotFoundError, ModuleNotFoundError, TypeError):
            # PyInstaller 冻结后 importlib.resources 可能失效，回退到 _MEIPASS
            bundled = getattr(sys, "_MEIPASS", None)
            candidates = []
            if bundled:
                candidates.append(Path(bundled) / "s7sim" / "web" / "index.html")
            candidates.append(Path(__file__).resolve().parent / "web" / "index.html")
            for path in candidates:
                if path.exists():
                    return path.read_bytes()
            raise

    def dispatch(self, handler: "ApiHandler", method: str) -> None:
        parsed = urlparse(handler.path)
        query = {k: v[0] for k, v in parse_qs(parsed.query).items()}
        params: dict[str, Any] = dict(query)
        if method == "POST":
            length = int(handler.headers.get("Content-Length", 0))
            raw = handler.rfile.read(length) if length else b"{}"
            try:
                params.update(json.loads(raw.decode("utf-8")))
            except json.JSONDecodeError as exc:
                return handler._json(400, {"ok": False, "error": f"JSON 格式错误: {exc}"})

        try:
            if method == "POST" and parsed.path.startswith("/api/action/"):
                name = parsed.path.rsplit("/", 1)[-1]
                result = self.engine.execute(name, **params)
                return handler._json(200, {"ok": True, "result": result})
            for entry in ROUTE_REGISTRY.all().values():
                if entry.method == method and entry.path == parsed.path:
                    return entry.handler(self, handler, params)
            return handler._json(404, {"ok": False, "error": "not found"})
        except Exception as exc:
            return handler._json(400, {"ok": False, "error": str(exc)})

    def make_httpd(self) -> ThreadingHTTPServer:
        ApiHandler.api = self
        return ThreadingHTTPServer((self.host, self.port), ApiHandler)

    def serve_forever(self) -> None:
        httpd = self.make_httpd()
        self.port = httpd.server_address[1]
        print(f"[signalforge] 界面地址: http://{self.host}:{self.port}/")
        print(f"SIGNALFORGE_READY http://127.0.0.1:{self.port}/", flush=True)
        print("[signalforge] 自动化: GET /pulse?addr=I0.1&count=1&width=0.6  |  GET /show")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            self.engine.stop()
            self.events.close()
            httpd.server_close()


class ApiHandler(BaseHTTPRequestHandler):
    api: ApiServer

    def _send(self, code: int, body: bytes, content_type: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        # 桌面壳与浏览器都复用同一 URL；禁止缓存，升级后不会继续用旧界面。
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: dict[str, Any]) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def do_GET(self) -> None:
        self.api.dispatch(self, "GET")

    def do_POST(self) -> None:
        self.api.dispatch(self, "POST")

    def log_message(self, fmt: str, *args: Any) -> None:
        if self.api.verbose:
            super().log_message(fmt, *args)


# ---------- 内置路由 ----------

@route("GET", "/")
def index(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    handler._send(200, api.index_bytes(), "text/html; charset=utf-8")


@route("GET", "/api/status")
def status(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    try:
        since = max(0, int(params.get("since", 0)))
    except (TypeError, ValueError):
        since = 0
    handler._json(200, api.status(since=since))


@route("GET", "/api/events")
def events(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    def integer(name: str, default: int) -> int:
        try:
            return int(params.get(name, default))
        except (TypeError, ValueError):
            return default
    handler._json(200, api.events.query(
        level=str(params.get("level", "all")),
        tag=str(params.get("tag", "all")),
        source=str(params.get("source", "all")),
        date_from=str(params.get("from", "")),
        date_to=str(params.get("to", "")),
        q=str(params.get("q", "")),
        page=integer("page", 1),
        page_size=integer("page_size", 25),
    ))


@route("GET", "/api/events/stats")
def events_stats(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    handler._json(200, api.events.stats())


@route("GET", "/api/config")
def get_config(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    handler._json(200, {"ok": True, "config": api.engine.config.to_dict()})


@route("GET", "/api/routes")
def routes(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    handler._json(
        200,
        {
            "ok": True,
            "routes": [
                {"method": r.method, "path": r.path} for r in ROUTE_REGISTRY.all().values()
            ],
        },
    )


@route("POST", "/api/start")
def start(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    api.engine.start()
    handler._json(200, {"ok": True})


@route("POST", "/api/stop")
def stop(api: ApiServer, handler: ApiHandler, _params: dict) -> None:
    api.engine.stop()
    handler._json(200, {"ok": True})


@route("POST", "/api/apply")
def apply(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    api.engine.apply_config(params or api.engine.config.to_dict())
    handler._json(200, {"ok": True})


@route("POST", "/api/config")
def set_config(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    api.engine.apply_config(params)
    handler._json(200, {"ok": True})


@route("GET", "/pulse")
def pulse_compat(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    api.engine.execute(
        "pulse",
        addr=params.get("addr") or params.get("a", ""),
        count=int(params.get("count", 1)),
        width_ms=float(params.get("width", api.engine.config.pulse.width_ms / 1000.0)) * 1000.0,
        gap_ms=float(params.get("gap", api.engine.config.pulse.gap_ms / 1000.0)) * 1000.0,
    )
    handler._json(200, {"ok": True})


@route("GET", "/show")
def show_compat(api: ApiServer, handler: ApiHandler, params: dict) -> None:
    addr = params.get("addr")
    values = {
        s["addr"]: bool(s["current"])
        for s in api.engine.status()["signals"]
        if addr is None or s["addr"] == addr
    }
    handler._json(200, {"ok": True, "values": values})

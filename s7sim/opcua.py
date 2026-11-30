"""可选 OPC UA 驱动：把引擎信号暴露为 OPC UA 节点。

设计边界：
- ``asyncua`` 是可选依赖，未安装时模块仍可导入，驱动注册但 ``available=False``。
- 节点标识与信号地址一一对应：``ns=<namespace>;s=<addr>``，例如 ``ns=2;s=I0.1``。
- 位地址暴露为 Boolean，Modbus 保持/输入寄存器暴露为 Int64（宽松类型，便于客户端直接写整数）。
- OPC 客户端写入经 setter 回落到引擎 driver（BothDriver 场景），不会形成两套状态。
"""

from __future__ import annotations

import asyncio
import threading
from typing import Any, Callable

from .address import is_modbus_key, parse_address
from .config import ServerConfig

try:  # 可选依赖：缺失时只降级本驱动，不影响 S7 / Modbus
    from asyncua import Server, ua

    HAS_ASYNCUA = True
except ImportError:  # pragma: no cover - 取决于部署环境
    Server = None  # type: ignore[assignment]
    ua = None  # type: ignore[assignment]
    HAS_ASYNCUA = False

DEFAULT_NAMESPACE_URI = "http://signalforge.local/opcua"


def _variant_for(addr: str, value: int) -> Any:
    """按地址类型构造 UA 变体；位地址 Boolean，寄存器 Int16。"""
    key, _, _ = parse_address(addr)
    if is_modbus_key(key) and key[0].name in ("HR", "IR"):
        return ua.Variant(int(value), ua.VariantType.Int64)
    return ua.Variant(bool(value), ua.VariantType.Boolean)


class OpcUaDriver:
    """把信号镜像为 OPC UA 节点，可与 BothDriver 绑定共用同一份状态。"""

    def __init__(self, config: ServerConfig, log: Callable[[str], None]):
        self.config = config
        self.log = log
        self.values: dict[str, int] = {}
        self._names: dict[str, str] = {}
        self._write_back: Callable[[str, int], None] | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._server: Any = None
        self._var_by_addr: dict[str, Any] = {}
        self._addr_by_node: dict[str, str] = {}
        self._folder: Any = None
        self._ns_index: int | None = None
        self._stop_event = threading.Event()
        self._ready = threading.Event()
        self.started = False

    # ---- 与主驱动绑定：OPC 写入回落到 S7 / Modbus，避免双状态 ----
    def bind(self, driver: Any) -> None:
        self._write_back = driver.write

    # ---- SignalDriver 接口 ----
    def add_signal(self, addr: str, value: int = 0) -> None:
        self.values[addr] = int(value)
        self._names.setdefault(addr, addr)
        if self.started and self._loop is not None:
            fut = asyncio.run_coroutine_threadsafe(self._add_node(addr), self._loop)
            fut.result(timeout=2)

    def read(self, addr: str) -> bool:
        return bool(self.values.get(addr, 0))

    def read_value(self, addr: str) -> int:
        return int(self.values.get(addr, 0))

    def write(self, addr: str, value: int) -> None:
        """引擎侧写入：更新镜像与节点，并透传到绑定的主驱动。"""
        self._apply(addr, value, write_back=True)

    def sync_value(self, addr: str, value: int) -> None:
        """主驱动侧写入后的镜像同步，不再回写主驱动（避免循环）。"""
        self._apply(addr, value, write_back=False)

    def start(self) -> None:
        if self.started:
            return
        if not HAS_ASYNCUA:
            raise RuntimeError("OPC UA 驱动需要 asyncua：pip install asyncua")
        self._stop_event.clear()
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True, name="opcua-server")
        self._thread.start()
        if not self._ready.wait(timeout=5):
            self.stop()
            raise RuntimeError("OPC UA Server 启动超时")
        self.started = True
        bind = self.config.bind_ip or "0.0.0.0"
        self.log(f"[driver] OPC UA Server 已启动 opc.tcp://{bind}:{self.config.opc_port}")

    def stop(self) -> None:
        if self._thread is None:
            return
        self._stop_event.set()
        self._thread.join(timeout=5)
        self._thread = None
        self._loop = None
        self._server = None
        self._var_by_addr.clear()
        self._addr_by_node.clear()
        was = self.started
        self.started = False
        if was:
            self.log("[driver] OPC UA Server 已停止")

    def describe(self) -> dict[str, Any]:
        bind = self.config.bind_ip or "0.0.0.0"
        return {
            "name": "opcua",
            "available": HAS_ASYNCUA,
            "endpoint": f"opc.tcp://{bind}:{self.config.opc_port}",
            "namespace": self.config.opc_namespace,
            "nodes": len(self._var_by_addr),
        }

    # ---- 内部：事件循环线程 ----
    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        try:
            loop.run_until_complete(self._serve())
        finally:
            loop.close()

    async def _serve(self) -> None:
        server = Server()
        self._server = server
        await server.init()
        server.set_endpoint(
            f"opc.tcp://{self.config.bind_ip or '0.0.0.0'}:{self.config.opc_port}/SignalForge/"
        )
        server.set_server_name("SignalForge OPC UA Server")
        idx = await server.register_namespace(self.config.opc_namespace)
        self._ns_index = idx
        self._folder = await server.nodes.objects.add_object(idx, "Signals")
        for addr in list(self.values):
            await self._add_node(addr)
        self._ready.set()
        async with server:
            while not self._stop_event.is_set():
                await asyncio.sleep(0.05)

    async def _add_node(self, addr: str) -> None:
        if addr in self._var_by_addr or self._server is None:
            return
        if self._folder is None or self._ns_index is None:
            return
        idx = self._ns_index
        nodeid = ua.NodeId(addr, idx)
        browse = self._names.get(addr, addr).replace("/", "_")
        var = await self._folder.add_variable(nodeid, browse, _variant_for(addr, self.values[addr]))
        await var.set_writable()
        self._server.iserver.set_attribute_value_setter(
            var.nodeid, self._on_client_write, ua.AttributeIds.Value
        )
        self._var_by_addr[addr] = var
        self._addr_by_node[str(var.nodeid)] = addr

    def _on_client_write(self, node: Any, attr: Any, dv: Any) -> None:
        """OPC 客户端写入：保留赋值并回写引擎。运行于事件循环线程。"""
        node.attributes[attr].value = dv
        addr = self._addr_by_node.get(str(node.nodeid))
        if addr is None:
            return
        raw = dv.Value.Value
        if isinstance(raw, bool):
            value = 1 if raw else 0
        else:
            try:
                value = int(raw)
            except (TypeError, ValueError):
                return
        if self.values.get(addr) == value:
            return  # 已与引擎一致，避免节点更新触发的回环
        self.values[addr] = value
        if self._write_back is not None:
            try:
                self._write_back(addr, value)
            except Exception as exc:  # 不让 OPC 客户端收到服务异常
                self.log(f"[opcua] 写入 {addr} 失败：{exc}")

    # ---- 内部：跨线程更新节点值 ----
    def _apply(self, addr: str, value: int, write_back: bool) -> None:
        self.values[addr] = int(value)
        if write_back and self._write_back is not None:
            self._write_back(addr, int(value))
        var = self._var_by_addr.get(addr)
        if var is None or self._loop is None or self._loop.is_closed():
            return
        coro = var.set_value(_variant_for(addr, int(value)))
        try:
            running = asyncio.get_running_loop()
        except RuntimeError:
            running = None
        if running is self._loop:
            self._loop.create_task(coro)
            return
        try:
            fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
            fut.result(timeout=2)
        except Exception:
            pass

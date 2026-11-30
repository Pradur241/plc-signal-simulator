"""信号驱动：默认把进程伪装成 S7 PLC，也可注册其它驱动。"""

from __future__ import annotations

import threading
from typing import Any, Callable, Protocol

from s7.server import Server
from s7.type import SrvArea
from s7.util import get_bool, set_bool

from .address import AddressKey, is_modbus_key, parse_address
from .config import ServerConfig
from .modbus import ModbusStore, ModbusTCPServer
from .opcua import HAS_ASYNCUA, OpcUaDriver
from .registry import DRIVER_REGISTRY


class SignalDriver(Protocol):
    def start(self) -> None: ...
    def stop(self) -> None: ...
    def add_signal(self, addr: str, value: int = 0) -> None: ...
    def read(self, addr: str) -> bool: ...
    def write(self, addr: str, value: int) -> None: ...


@DRIVER_REGISTRY.register("snap7")
class Snap7ServerDriver:
    """用 python-snap7 Server 注册 I/Q/M/DB 共享缓冲区。"""

    def __init__(self, config: ServerConfig, log: Callable[[str], None]):
        self.config = config
        self.log = log
        self.server = Server()
        self.buffers: dict[AddressKey, bytearray] = {}
        self.lock = threading.RLock()
        self.started = False

    def _ensure_area(self, key: AddressKey) -> bytearray:
        if key not in self.buffers:
            buf = bytearray(self.config.area_size)
            self.buffers[key] = buf
            self.server.register_area(key[0], key[1], buf)
        return self.buffers[key]

    def add_signal(self, addr: str, value: int = 0) -> None:
        key, byte, bit = parse_address(addr)
        buf = self._ensure_area(key)
        if byte >= len(buf):
            raise ValueError(f"地址 {addr} 超出区域大小 {len(buf)} 字节")
        set_bool(buf, byte, bit, bool(value))

    def start(self) -> None:
        for area in (SrvArea.PE, SrvArea.PA, SrvArea.MK):
            self._ensure_area((area, 0))
        self.server.set_cpu_status(8)
        bind = self.config.bind_ip or "0.0.0.0"
        if bind == "0.0.0.0":
            rc = self.server.start(tcp_port=self.config.port)
        else:
            rc = self.server.start_to(bind, tcp_port=self.config.port)
        if rc != 0:
            raise RuntimeError(f"S7 Server 启动失败，返回码 {rc}")
        self.started = True
        self.log(f"[driver] S7 Server 已启动 {bind}:{self.config.port}")

    def stop(self) -> None:
        if self.started:
            self.server.stop()
            self.started = False
            self.log("[driver] S7 Server 已停止")

    def _locate(self, addr: str):
        key, byte, bit = parse_address(addr)
        buf = self.buffers.get(key)
        if buf is None or byte >= len(buf):
            raise KeyError(f"未注册或越界: {addr}")
        return buf, byte, bit

    def read(self, addr: str) -> bool:
        buf, byte, bit = self._locate(addr)
        with self.lock:
            return bool(get_bool(buf, byte, bit))

    def read_value(self, addr: str) -> int:
        """S7 全是位地址，数值即 0/1。"""
        return int(self.read(addr))

    def write(self, addr: str, value: int) -> None:
        buf, byte, bit = self._locate(addr)
        with self.lock:
            set_bool(buf, byte, bit, bool(value))

    def describe(self) -> dict[str, Any]:
        return {"name": "snap7", "areas": [f"{k[0]}/{k[1]}" for k in self.buffers]}


@DRIVER_REGISTRY.register("modbus")
class ModbusDriver:
    """把进程伪装成 Modbus TCP 从站，支持线圈/离散输入/保持/输入寄存器。"""

    def __init__(self, config: ServerConfig, log: Callable[[str], None]):
        self.config = config
        self.log = log
        self.store = ModbusStore()
        self.server: ModbusTCPServer | None = None
        self.thread: threading.Thread | None = None

    def add_signal(self, addr: str, value: int = 0) -> None:
        key, _, _ = parse_address(addr)
        if not is_modbus_key(key):
            raise ValueError(f"Modbus 驱动不支持地址 {addr}，需 COIL/DI/HR/IR 前缀")
        self.store.set(key[0], key[1], value)

    def start(self) -> None:
        if self.server is not None:
            return
        bind = self.config.bind_ip or "0.0.0.0"
        self.server = ModbusTCPServer(
            (bind, self.config.modbus_port), self.store, self.config.modbus_unit_id
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.log(
            f"[driver] Modbus TCP 从站已启动 {bind}:{self.config.modbus_port} "
            f"unit={self.config.modbus_unit_id}"
        )

    def stop(self) -> None:
        if self.server is None:
            return
        self.server.shutdown()
        self.server.server_close()
        self.server = None
        self.thread = None
        self.log("[driver] Modbus TCP 从站已停止")

    def _locate(self, addr: str):
        key, _, _ = parse_address(addr)
        if not is_modbus_key(key):
            raise KeyError(f"非 Modbus 地址: {addr}")
        return key

    def read(self, addr: str) -> bool:
        key = self._locate(addr)
        return bool(self.store.get(key[0], key[1]))

    def read_value(self, addr: str) -> int:
        """寄存器地址返回原始整数；线圈/离散输入返回 0/1。"""
        key = self._locate(addr)
        return int(self.store.get(key[0], key[1]))

    def write(self, addr: str, value: int) -> None:
        key = self._locate(addr)
        self.store.set(key[0], key[1], value)

    def describe(self) -> dict[str, Any]:
        return {
            "name": "modbus",
            "port": self.config.modbus_port,
            "unit_id": self.config.modbus_unit_id,
            "coils": len(self.store.coils),
            "discrete": len(self.store.discrete),
            "holding": len(self.store.holding),
            "input_regs": len(self.store.input_regs),
        }


@DRIVER_REGISTRY.register("opcua")
class OpcUaOnlyDriver(OpcUaDriver):
    """单独使用 OPC UA 模式；值保存在驱动自身镜像中。"""


@DRIVER_REGISTRY.register("both")
class BothDriver:
    """S7、Modbus 与 OPC UA 可并行运行，按地址前缀分发；协议可独立启停。"""

    ALIASES = {
        "s7": ("s7", "snap7", "plc"),
        "modbus": ("modbus", "mb", "modbus_tcp"),
        "opc": ("opc", "opcua", "opc_ua"),
    }

    def __init__(self, config: ServerConfig, log: Callable[[str], None]):
        self.config = config
        self.log = log
        self.s7 = Snap7ServerDriver(config, log)
        self.modbus = ModbusDriver(config, log)
        self.opc = OpcUaDriver(config, log)
        self.opc.bind(self)

    @classmethod
    def normalize(cls, name: str) -> str:
        key = str(name).strip().lower()
        for protocol, aliases in cls.ALIASES.items():
            if key in aliases:
                return protocol
        raise ValueError(f"未知协议 {name!r}，可选 s7 / modbus / opc")

    def _member(self, name: str):
        protocol = self.normalize(name)
        if protocol == "s7":
            return self.s7
        if protocol == "modbus":
            return self.modbus
        return self.opc

    def _pick(self, addr: str):
        key, _, _ = parse_address(addr)
        return self.modbus if is_modbus_key(key) else self.s7

    def add_signal(self, addr: str, value: int = 0) -> None:
        self._pick(addr).add_signal(addr, value)
        self.opc.add_signal(addr, value)

    def start(self) -> None:
        self.s7.start()
        self.modbus.start()
        self.opc.start()

    def stop(self) -> None:
        self.opc.stop()
        self.modbus.stop()
        self.s7.stop()

    def start_protocol(self, name: str) -> None:
        """只启动指定协议，另一个协议的状态不变。"""
        member = self._member(name)
        member.start()
        self.log(f"[driver] {self.normalize(name).upper()} 已启动")

    def stop_protocol(self, name: str) -> None:
        """只停止指定协议，另一个协议的状态不变。"""
        protocol = self.normalize(name)
        self._member(protocol).stop()
        self.log(f"[driver] {protocol.upper()} 已停止")

    def protocol_status(self) -> dict[str, dict[str, bool]]:
        return {
            "s7": {"available": True, "running": bool(self.s7.started)},
            "modbus": {"available": True, "running": self.modbus.server is not None},
            "opc": {"available": HAS_ASYNCUA, "running": bool(self.opc.started)},
        }

    def read(self, addr: str) -> bool:
        return self._pick(addr).read(addr)

    def read_value(self, addr: str) -> int:
        return self._pick(addr).read_value(addr)

    def write(self, addr: str, value: int) -> None:
        self._pick(addr).write(addr, value)
        self.opc.sync_value(addr, value)

    def describe(self) -> dict[str, Any]:
        return {
            "name": "both",
            "protocols": self.protocol_status(),
            "s7": self.s7.describe(),
            "modbus": self.modbus.describe(),
            "opc": self.opc.describe(),
        }

"""客户端调试：主动连接真实 PLC，读/写信号。

定位：
- 命令行诊断工具只读 S7、轮询打印，用于现场快速抓信号。
- 本模块是 Web 工具内的多协议客户端台（S7 + Modbus、读写双向、报文日志），
  与本项目的虚拟 PLC 服务端共存，形成「客户端+服务端一体」的工作台。
- 不做无限轮询/上升沿统计，那属于命令行诊断工具职责；界面上的「持续读」
  由前端按间隔反复调用 probe_read，本模块只保证单次读的会话级串行。

设计约束：
- S7 复用 vendored snap7 Client；Modbus 使用自研 TCP 主站（与从站共用帧定义）。
- 会话按 session_id 管理，支持同时连接多个 PLC；所有会话由 ProbeManager 持有。
- 报文日志环形缓冲（每会话 50 帧），供界面展示最近收发。
"""

from __future__ import annotations

import socket
import struct
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from snap7.client import Client as S7Client
from snap7.type import Area as S7Area, WordLen

from .address import AddressError, ModbusArea, SrvArea, parse_address
from .frame import build_modbus_request, bytes_to_hex

PROTOCOLS = ("s7", "modbus")
MAX_FRAMES = 50
DEFAULT_TIMEOUT_MS = 3000

_S7_AREA = {
    SrvArea.PE: S7Area.PE,
    SrvArea.PA: S7Area.PA,
    SrvArea.MK: S7Area.MK,
    SrvArea.DB: S7Area.DB,
}
_MB_READ_FUNC = {
    ModbusArea.COIL: 0x01,
    ModbusArea.DI: 0x02,
    ModbusArea.HR: 0x03,
    ModbusArea.IR: 0x04,
}
_MB_WRITE_FUNC = {ModbusArea.COIL: 0x05, ModbusArea.HR: 0x06}
_MB_READONLY = {ModbusArea.DI, ModbusArea.IR}
_MB_FUNC_NAMES = {
    0x01: "读线圈", 0x02: "读离散输入", 0x03: "读保持寄存器", 0x04: "读输入寄存器",
    0x05: "写单线圈", 0x06: "写单寄存器", 0x0F: "写多线圈", 0x10: "写多寄存器",
}


class ProbeError(ValueError):
    """连接、读写或报文交互失败。"""


@dataclass
class ProbeSession:
    id: str
    protocol: str
    host: str
    port: int
    params: dict[str, Any]
    connected_at: float
    frames: deque = field(default_factory=lambda: deque(maxlen=MAX_FRAMES))
    client: Any = None    # S7: S7Client；Modbus: socket.socket
    tx_counter: int = 0
    lock: Any = field(default_factory=threading.RLock)  # 同一会话的读/写/断连串行化

    def log(self, direction: str, data: bytes, note: str = "") -> None:
        now = time.time()
        ts = time.strftime("%H:%M:%S", time.localtime(now)) + f".{int(now % 1 * 1000):03d}"
        self.frames.append({
            "ts": ts,
            "dir": direction,
            "hex": bytes_to_hex(data),
            "result": "",  # 由 read/write 回填读回值或写入结果
            "note": note,
        })

    def snapshot(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "protocol": self.protocol,
            "host": self.host,
            "port": self.port,
            "params": dict(self.params),
            "connected_at": self.connected_at,
            "frames": len(self.frames),
        }


class ProbeManager:
    """管理多个真实 PLC 客户端会话。线程安全（HTTP 层可能并发）。"""

    def __init__(self) -> None:
        self._sessions: dict[str, ProbeSession] = {}
        self._counter = 0
        self._lock = threading.RLock()

    # ---------- 会话生命周期 ----------

    def connect(self, protocol: str, host: str, port: int | None = None,
                rack: int = 0, slot: int = 1, unit_id: int = 1,
                timeout_ms: int = DEFAULT_TIMEOUT_MS) -> dict[str, Any]:
        protocol = str(protocol).strip().lower()
        if protocol not in PROTOCOLS:
            raise ProbeError(f"不支持的协议 {protocol!r}，可选: {', '.join(PROTOCOLS)}")
        host = str(host or "").strip()
        if not host:
            raise ProbeError("host 不能为空")
        timeout_ms = int(timeout_ms)
        if timeout_ms <= 0:
            raise ProbeError("timeout_ms 必须大于 0")
        if protocol == "s7":
            port = int(port or 102)
            rack, slot = int(rack), int(slot)
            if not (0 <= port <= 65535):
                raise ProbeError(f"端口非法: {port}")
            client = S7Client()
            try:
                client.connect(host, rack, slot, port)
            except Exception as exc:
                raise ProbeError(f"S7 连接失败 {host}:{port}/{rack}/{slot}: {exc}") from exc
            params = {"rack": rack, "slot": slot, "timeout_ms": timeout_ms}
        else:
            port = int(port or 502)
            unit_id = int(unit_id)
            if not (0 <= port <= 65535):
                raise ProbeError(f"端口非法: {port}")
            if not (0 <= unit_id <= 255):
                raise ProbeError("unit_id 必须在 0-255")
            try:
                client = socket.create_connection((host, port), timeout=timeout_ms / 1000)
                client.settimeout(timeout_ms / 1000)
            except Exception as exc:
                raise ProbeError(f"Modbus 连接失败 {host}:{port}: {exc}") from exc
            params = {"unit_id": unit_id, "timeout_ms": timeout_ms}

        with self._lock:
            self._counter += 1
            prefix = "s7" if protocol == "s7" else "mb"
            sid = f"{prefix}-{self._counter}"
            session = ProbeSession(
                id=sid, protocol=protocol, host=host, port=port,
                params=params, connected_at=time.time(), client=client,
            )
            self._sessions[sid] = session
        return session.snapshot()

    def disconnect(self, session_id: str | None = None) -> dict[str, Any]:
        with self._lock:
            targets = ([session_id] if session_id else list(self._sessions))
            if session_id and session_id not in self._sessions:
                raise ProbeError(f"会话不存在: {session_id}")
            closed = []
            for sid in targets:
                session = self._sessions.pop(sid)
                with session.lock:  # 等当前读/写完成再关 socket
                    try:
                        if session.protocol == "s7":
                            session.client.disconnect()
                        else:
                            session.client.close()
                    except Exception:
                        pass  # 断开失败不影响会话移除
                closed.append(sid)
        return {"action": "probe_disconnect", "closed": closed, "count": len(closed)}

    def list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [s.snapshot() for s in self._sessions.values()]

    def frames(self, session_id: str) -> dict[str, Any]:
        session = self._get(session_id)
        with session.lock:
            return {"action": "probe_frames", "id": session_id, "frames": list(session.frames)}

    def close_all(self) -> None:
        with self._lock:
            for sid in list(self._sessions):
                try:
                    self.disconnect(sid)
                except Exception:
                    pass

    def _get(self, session_id: str) -> ProbeSession:
        with self._lock:
            session = self._sessions.get(str(session_id or ""))
        if session is None:
            raise ProbeError(f"会话不存在: {session_id}")
        return session

    # ---------- 读写 ----------

    def read(self, session_id: str, addr: str, count: int = 1) -> dict[str, Any]:
        session = self._get(session_id)
        (key, index), byte_off, bit = _parse(addr)
        count = int(count)
        if count <= 0 or count > 125:
            raise ProbeError("count 必须在 1-125")
        with session.lock:
            if session.protocol == "s7":
                if isinstance(key, ModbusArea):
                    raise ProbeError(f"会话 {session_id} 是 S7 客户端，不能读 Modbus 地址 {addr}")
                values, raw = self._s7_read(session, key, index, byte_off, bit, count)
            else:
                if not isinstance(key, ModbusArea):
                    raise ProbeError(f"会话 {session_id} 是 Modbus 客户端，不能读 S7 地址 {addr}")
                values, raw = self._mb_read(session, key, index, count)
        result = values[0] if len(values) == 1 else values
        # 把读回值回填到本次操作最后一条帧（S7=DATA，Modbus=RX）
        with session.lock:
            if session.frames:
                session.frames[-1]["result"] = f"读回 {result}"
        return {
            "action": "probe_read", "id": session_id, "addr": addr,
            "value": result, "values": values, "raw_hex": raw,
        }

    def write(self, session_id: str, addr: str, value: int) -> dict[str, Any]:
        session = self._get(session_id)
        (key, index), byte_off, bit = _parse(addr)
        value = int(value)
        with session.lock:
            if session.protocol == "s7":
                if isinstance(key, ModbusArea):
                    raise ProbeError(f"会话 {session_id} 是 S7 客户端，不能写 Modbus 地址 {addr}")
                if not (0 <= value <= 255):
                    raise ProbeError("S7 写入值必须在 0-255（位地址用 0/1）")
                self._s7_write(session, key, index, byte_off, bit, value)
            else:
                if not isinstance(key, ModbusArea):
                    raise ProbeError(f"会话 {session_id} 是 Modbus 客户端，不能写 S7 地址 {addr}")
                if key in _MB_READONLY:
                    raise ProbeError(f"{key.name} 是只读区，不能写入")
                if not (0 <= value <= 65535):
                    raise ProbeError("Modbus 写入值必须在 0-65535")
                self._mb_write(session, key, index, value)
        with session.lock:
            if session.frames:
                session.frames[-1]["result"] = f"写入 {value} 成功"
        return {"action": "probe_write", "id": session_id, "addr": addr, "value": value}

    # ---------- S7 ----------

    @staticmethod
    def _s7_read(session: ProbeSession, srv_area: SrvArea, index: int,
                 byte_off: int, bit: int, count: int) -> tuple[list[int], str]:
        area = _S7_AREA[srv_area]
        db = index if srv_area == SrvArea.DB else 0
        size = 1 if bit is not None else count
        try:
            data = bytes(session.client.read_area(area, db, byte_off, size, WordLen.Byte))
        except Exception as exc:
            raise ProbeError(f"S7 读失败 {srv_area.name} {byte_off}: {exc}") from exc
        # snap7 封装了 S7comm 报文，这里只能拿到数据字节。诚实标注，不冒充原始报文。
        session.log("DATA", data, f"读 {srv_area.name} {byte_off}+{size} 数据字节（非原始报文）")
        if bit is not None:
            return [(data[0] >> bit) & 1], bytes_to_hex(data)
        return list(data), bytes_to_hex(data)

    @staticmethod
    def _s7_write(session: ProbeSession, srv_area: SrvArea, index: int,
                  byte_off: int, bit: int, value: int) -> None:
        area = _S7_AREA[srv_area]
        db = index if srv_area == SrvArea.DB else 0
        if bit is not None:
            if value not in (0, 1):
                raise ProbeError("位地址写入值只能是 0 或 1")
            try:
                current = bytes(session.client.read_area(area, db, byte_off, 1, WordLen.Byte))
                new = (current[0] & ~(1 << bit)) | (value << bit)
                session.client.write_area(area, db, byte_off, bytearray([new]), WordLen.Byte)
                session.log("DATA", bytes([new]), f"写 {srv_area.name}{byte_off}.{bit}={value}（非原始报文）")
            except Exception as exc:
                raise ProbeError(f"S7 写位失败 {srv_area.name}{byte_off}.{bit}: {exc}") from exc
        else:
            try:
                session.client.write_area(area, db, byte_off, bytearray([value]), WordLen.Byte)
                session.log("DATA", bytes([value]), f"写 {srv_area.name} {byte_off}={value}（非原始报文）")
            except Exception as exc:
                raise ProbeError(f"S7 写失败 {srv_area.name} {byte_off}: {exc}") from exc

    # ---------- Modbus ----------

    @staticmethod
    def _mb_exchange(session: ProbeSession, request: bytes) -> bytes:
        session.tx_counter += 1
        session.log("TX", request)
        sock = session.client
        try:
            sock.sendall(request)
            header = _recv_exact(sock, 7)
            tx_id, proto, length, unit = struct.unpack(">HHHB", header)
            if proto != 0:
                raise ProbeError(f"MBAP 协议标识应为 0，实际 {proto}")
            if length < 2 or length > 250:
                raise ProbeError(f"MBAP 长度非法: {length}")
            payload = _recv_exact(sock, length - 1)
        except (socket.timeout, OSError) as exc:
            raise ProbeError(f"Modbus 通信失败: {exc}") from exc
        response = header + payload
        session.log("RX", response)
        func = payload[0]
        if func & 0x80:
            code = payload[1] if len(payload) > 1 else 0
            raise ProbeError(f"Modbus 异常响应 func=0x{func & 0x7F:02X} code=0x{code:02X}")
        return response

    @classmethod
    def _mb_read(cls, session: ProbeSession, area: ModbusArea,
                 index: int, count: int) -> tuple[list[int], str]:
        unit = int(session.params["unit_id"])
        func = _MB_READ_FUNC[area]
        request = build_modbus_request(unit, func, index, count=count,
                                       transaction_id=session.tx_counter + 1)
        response = cls._mb_exchange(session, request)
        payload = response[7:]
        byte_count = payload[1]
        if area in (ModbusArea.COIL, ModbusArea.DI):
            values = [(payload[2 + i // 8] >> (i % 8)) & 1 for i in range(min(count, byte_count * 8))]
        else:
            words = min(count, byte_count // 2)
            values = [struct.unpack(">H", payload[2 + i * 2:4 + i * 2])[0] for i in range(words)]
        return values, bytes_to_hex(response)

    @classmethod
    def _mb_write(cls, session: ProbeSession, area: ModbusArea,
                  index: int, value: int) -> None:
        unit = int(session.params["unit_id"])
        func = _MB_WRITE_FUNC[area]
        request = build_modbus_request(unit, func, index, value=value,
                                       transaction_id=session.tx_counter + 1)
        cls._mb_exchange(session, request)


def _recv_exact(sock: socket.socket, size: int) -> bytes:
    out = bytearray()
    while len(out) < size:
        chunk = sock.recv(size - len(out))
        if not chunk:
            raise ProbeError("连接被对端关闭")
        out.extend(chunk)
    return bytes(out)


def _parse(addr: str) -> tuple[tuple[Any, int], int, int]:
    try:
        return parse_address(addr)
    except AddressError as exc:
        raise ProbeError(str(exc)) from exc

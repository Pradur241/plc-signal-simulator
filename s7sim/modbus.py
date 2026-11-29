"""纯 Python Modbus TCP 从站：供上游 Modbus 主站轮询/写入模拟信号。

支持功能码：01/02/03/04 读，05/06/0F/10 写。无外部依赖，便于打包。
"""

from __future__ import annotations

import socket
import socketserver
import struct
import threading
from typing import Iterable

from .address import ModbusArea

ILLEGAL_FUNCTION = 0x01
ILLEGAL_DATA_VALUE = 0x03
SERVER_DEVICE_FAILURE = 0x04

MAX_BITS = 2000
MAX_REGS = 125


class ModbusStore:
    """四个数据区，地址到值的映射；未写过的地址读 0。"""

    def __init__(self) -> None:
        self.coils: dict[int, int] = {}
        self.discrete: dict[int, int] = {}
        self.holding: dict[int, int] = {}
        self.input_regs: dict[int, int] = {}
        self.lock = threading.RLock()

    def _bits(self, area: ModbusArea) -> dict[int, int]:
        return self.coils if area == ModbusArea.COIL else self.discrete

    def _regs(self, area: ModbusArea) -> dict[int, int]:
        return self.holding if area == ModbusArea.HR else self.input_regs

    def get(self, area: ModbusArea, index: int) -> int:
        with self.lock:
            store = self._bits(area) if area in (ModbusArea.COIL, ModbusArea.DI) else self._regs(area)
            return int(store.get(index, 0))

    def set(self, area: ModbusArea, index: int, value: int) -> None:
        with self.lock:
            store = self._bits(area) if area in (ModbusArea.COIL, ModbusArea.DI) else self._regs(area)
            store[index] = int(value)

    def read_bits(self, area: ModbusArea, start: int, count: int) -> list[int]:
        with self.lock:
            store = self._bits(area)
            return [int(store.get(start + i, 0)) for i in range(count)]

    def write_bits(self, area: ModbusArea, start: int, values: Iterable[int]) -> None:
        with self.lock:
            store = self._bits(area)
            for offset, value in enumerate(values):
                store[start + offset] = int(value)

    def read_regs(self, area: ModbusArea, start: int, count: int) -> list[int]:
        with self.lock:
            store = self._regs(area)
            return [int(store.get(start + i, 0)) for i in range(count)]

    def write_regs(self, area: ModbusArea, start: int, values: Iterable[int]) -> None:
        with self.lock:
            store = self._regs(area)
            for offset, value in enumerate(values):
                store[start + offset] = int(value)


def _exception(func: int, code: int) -> bytes:
    return bytes([func | 0x80, code])


class ModbusProtocol:
    """无状态 PDU 处理器，便于单独测试。"""

    def __init__(self, store: ModbusStore):
        self.store = store

    def handle(self, pdu: bytes) -> bytes:
        if not pdu:
            return _exception(0, ILLEGAL_DATA_VALUE)
        func = pdu[0]
        try:
            if func in (0x01, 0x02):
                return self._read_bits(func, pdu)
            if func in (0x03, 0x04):
                return self._read_regs(func, pdu)
            if func == 0x05:
                return self._write_single_coil(pdu)
            if func == 0x06:
                return self._write_single_register(pdu)
            if func == 0x0F:
                return self._write_multiple_coils(pdu)
            if func == 0x10:
                return self._write_multiple_registers(pdu)
            return _exception(func, ILLEGAL_FUNCTION)
        except Exception:
            return _exception(func, SERVER_DEVICE_FAILURE)

    def _read_bits(self, func: int, pdu: bytes) -> bytes:
        if len(pdu) != 5:
            return _exception(func, ILLEGAL_DATA_VALUE)
        start = int.from_bytes(pdu[1:3], "big")
        count = int.from_bytes(pdu[3:5], "big")
        if count == 0 or count > MAX_BITS:
            return _exception(func, ILLEGAL_DATA_VALUE)
        area = ModbusArea.COIL if func == 0x01 else ModbusArea.DI
        values = self.store.read_bits(area, start, count)
        data = bytearray()
        for offset in range(0, count, 8):
            byte = 0
            for bit_index, value in enumerate(values[offset:offset + 8]):
                if value:
                    byte |= 1 << bit_index
            data.append(byte)
        return bytes([func, len(data)]) + bytes(data)

    def _read_regs(self, func: int, pdu: bytes) -> bytes:
        if len(pdu) != 5:
            return _exception(func, ILLEGAL_DATA_VALUE)
        start = int.from_bytes(pdu[1:3], "big")
        count = int.from_bytes(pdu[3:5], "big")
        if count == 0 or count > MAX_REGS:
            return _exception(func, ILLEGAL_DATA_VALUE)
        area = ModbusArea.HR if func == 0x03 else ModbusArea.IR
        values = self.store.read_regs(area, start, count)
        data = bytearray()
        for value in values:
            data += (value & 0xFFFF).to_bytes(2, "big")
        return bytes([func, len(data)]) + bytes(data)

    def _write_single_coil(self, pdu: bytes) -> bytes:
        if len(pdu) != 5:
            return _exception(0x05, ILLEGAL_DATA_VALUE)
        address = int.from_bytes(pdu[1:3], "big")
        raw = int.from_bytes(pdu[3:5], "big")
        if raw not in (0x0000, 0xFF00):
            return _exception(0x05, ILLEGAL_DATA_VALUE)
        self.store.set(ModbusArea.COIL, address, 1 if raw == 0xFF00 else 0)
        return pdu

    def _write_single_register(self, pdu: bytes) -> bytes:
        if len(pdu) != 5:
            return _exception(0x06, ILLEGAL_DATA_VALUE)
        address = int.from_bytes(pdu[1:3], "big")
        value = int.from_bytes(pdu[3:5], "big")
        self.store.set(ModbusArea.HR, address, value)
        return pdu

    def _write_multiple_coils(self, pdu: bytes) -> bytes:
        if len(pdu) < 6:
            return _exception(0x0F, ILLEGAL_DATA_VALUE)
        start = int.from_bytes(pdu[1:3], "big")
        count = int.from_bytes(pdu[3:5], "big")
        byte_count = pdu[5]
        if count == 0 or count > MAX_BITS or byte_count != (count + 7) // 8:
            return _exception(0x0F, ILLEGAL_DATA_VALUE)
        if len(pdu) != 6 + byte_count:
            return _exception(0x0F, ILLEGAL_DATA_VALUE)
        values = [
            (pdu[6 + i // 8] >> (i % 8)) & 1
            for i in range(count)
        ]
        self.store.write_bits(ModbusArea.COIL, start, values)
        return pdu[:5]

    def _write_multiple_registers(self, pdu: bytes) -> bytes:
        if len(pdu) < 6:
            return _exception(0x10, ILLEGAL_DATA_VALUE)
        start = int.from_bytes(pdu[1:3], "big")
        count = int.from_bytes(pdu[3:5], "big")
        byte_count = pdu[5]
        if count == 0 or count > MAX_REGS or byte_count != count * 2:
            return _exception(0x10, ILLEGAL_DATA_VALUE)
        if len(pdu) != 6 + byte_count:
            return _exception(0x10, ILLEGAL_DATA_VALUE)
        values = [
            int.from_bytes(pdu[6 + i * 2:8 + i * 2], "big")
            for i in range(count)
        ]
        self.store.write_regs(ModbusArea.HR, start, values)
        return pdu[:5]


class ModbusRequestHandler(socketserver.BaseRequestHandler):
    def handle(self) -> None:
        self.request.settimeout(5.0)
        while True:
            try:
                header = self._recv_exact(7)
                if header is None:
                    return
                transaction_id, protocol_id, length, unit_id = struct.unpack(">HHHB", header)
                if protocol_id != 0 or length < 2 or length > 260:
                    return
                pdu = self._recv_exact(length - 1)
                if pdu is None:
                    return
                response = self.server.protocol.handle(pdu)
                frame = struct.pack(">HHHB", transaction_id, 0, len(response) + 1, unit_id) + response
                self.request.sendall(frame)
            except (socket.timeout, OSError, ConnectionError):
                return

    def _recv_exact(self, size: int) -> bytes | None:
        buffer = bytearray()
        while len(buffer) < size:
            chunk = self.request.recv(size - len(buffer))
            if not chunk:
                return None
            buffer += chunk
        return bytes(buffer)


class ModbusTCPServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address: tuple[str, int], store: ModbusStore, unit_id: int = 1):
        self.store = store
        self.unit_id = unit_id
        self.protocol = ModbusProtocol(store)
        super().__init__(address, ModbusRequestHandler)


def write_single_coil_frame(unit_id: int, address: int, value: int) -> bytes:
    """构造 FC05 请求帧，便于自检与测试（transaction_id=1）。"""
    pdu = struct.pack(">BHH", 0x05, address, 0xFF00 if value else 0x0000)
    return struct.pack(">HHHB", 1, 0, len(pdu) + 1, unit_id) + pdu


def read_coils_frame(unit_id: int, address: int, count: int) -> bytes:
    """构造 FC01 请求帧。"""
    pdu = struct.pack(">BHH", 0x01, address, count)
    return struct.pack(">HHHB", 1, 0, len(pdu) + 1, unit_id) + pdu

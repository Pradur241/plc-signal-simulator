"""用真实 TCP 客户端验证内置 S7 Server 与 Modbus Server。"""

from __future__ import annotations

import socket

from s7 import Client
from s7.type import Area
from s7.util import get_bool

from .config import AppConfig
from .engine import S7Engine
from .modbus import read_coils_frame, write_single_coil_frame


def _test_modbus(host: str, port: int, unit_id: int) -> None:
    sock = socket.create_connection((host, port), timeout=3)
    try:
        sock.sendall(write_single_coil_frame(unit_id, 0, 1))
        frame = sock.recv(256)
        if len(frame) < 9 or frame[7] != 0x05:
            raise AssertionError(f"FC05 异常响应: {frame.hex()}")

        sock.sendall(read_coils_frame(unit_id, 0, 1))
        frame = sock.recv(256)
        if len(frame) < 10 or frame[7] != 0x01 or frame[8] != 1 or not (frame[9] & 0x01):
            raise AssertionError(f"FC01 读回异常: {frame.hex()}")
        print(f"[selftest] Modbus TCP 往返 OK (COIL0=1)")
    finally:
        sock.close()


def run_selftest(port: int = 11022, bind_ip: str = "127.0.0.1", modbus_port: int = 5021) -> None:
    config = AppConfig.from_dict(
        {
            "server": {
                "port": port,
                "bind_ip": bind_ip,
                "area_size": 4096,
                "modbus_port": modbus_port,
            },
            "signals": {"I0.1": 0, "DB1.DBX0.0": 0, "COIL0": 0, "HR0": 0},
        }
    )
    engine = S7Engine(config, driver_name="both")
    engine.start()
    try:
        client = Client()
        client.connect(bind_ip, 0, 1, tcp_port=port)
        try:
            raw = client.read_area(Area.PE, 0, 0, 1)
            client.write_area(Area.PE, 0, 0, bytearray([0x02]))
            assert get_bool(client.read_area(Area.PE, 0, 0, 1), 0, 1) is True
            client.db_write(1, 0, bytearray([0x01]))
            assert get_bool(client.db_read(1, 0, 1), 0, 0) is True
            print(f"[selftest] S7 TCP 往返 OK (I区首字节=0x{raw[0]:02X})")
        finally:
            client.disconnect()

        _test_modbus(
            "127.0.0.1" if bind_ip == "0.0.0.0" else bind_ip,
            modbus_port,
            config.server.modbus_unit_id,
        )
        engine.execute("pulse", addr="I0.1", count=1, width_ms=200, gap_ms=0)
        print("[selftest] 完成")
    finally:
        engine.stop()

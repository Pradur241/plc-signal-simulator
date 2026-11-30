"""不依赖真实 PLC 的冒烟测试：python -m unittest discover -s tests。"""

import json
import socket
import struct
import threading
import time
import unittest
import urllib.request
from pathlib import Path

from s7sim.address import ModbusArea, is_modbus_key, parse_address
from s7sim.config import AppConfig
from s7sim.drivers import ModbusDriver
from s7sim.engine import S7Engine
from s7sim.events import EventBus
from s7sim.modbus import (
    ModbusProtocol,
    ModbusStore,
    read_coils_frame,
    write_single_coil_frame,
)
from s7sim.registry import ACTION_REGISTRY, DRIVER_REGISTRY, ROUTE_REGISTRY
from s7sim.server import ApiServer

ROOT = Path(__file__).resolve().parents[1]


class FakeDriver:
    def __init__(self, config, log):
        self.config = config
        self.log = log
        self.values = {}
        self.started = False

    def add_signal(self, addr, value=0):
        self.values[addr] = bool(value)

    def read(self, addr):
        return self.values.get(addr, False)

    def write(self, addr, value):
        self.values[addr] = bool(value)

    def start(self):
        self.started = True

    def stop(self):
        self.started = False


DRIVER_REGISTRY.register("fake-test", FakeDriver)


class ConfigTests(unittest.TestCase):
    def test_flat_config(self):
        cfg = AppConfig.from_dict({"I0.1": 0, "DB200.DBX1082.0": 1})
        self.assertEqual(len(cfg.signals), 2)
        self.assertEqual(cfg.signals[1].value, 1)

    def test_versioned_config_file(self):
        cfg = AppConfig.from_file(ROOT / "bin" / "signals.gui.json")
        self.assertEqual(cfg.server.port, 102)
        self.assertEqual(cfg.driver, "both")
        self.assertEqual(cfg.server.modbus_port, 5020)
        self.assertEqual(len(cfg.signals), 9)

    def test_address_parsing(self):
        key, byte, bit = parse_address("M10.0")
        self.assertEqual((byte, bit), (10, 0))
        key, byte, bit = parse_address("DB200.DBX1082.0")
        self.assertEqual((byte, bit), (1082, 0))
        key, byte, bit = parse_address("COIL7")
        self.assertEqual(key, (ModbusArea.COIL, 7))
        self.assertTrue(is_modbus_key(key))
        self.assertEqual((byte, bit), (0, 0))
        self.assertEqual(parse_address("hr3")[0], (ModbusArea.HR, 3))


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.logs = []
        bus = EventBus()
        bus.subscribe("log", lambda e: self.logs.append(e["text"]))
        self.engine = S7Engine(AppConfig.from_dict({"I0.1": 0}), "fake-test", bus)

    def test_pulse_writes_high_then_low(self):
        self.engine._pulse("I0.1", 1, 0.001, 0)
        self.assertFalse(self.engine.driver.read("I0.1"))
        self.assertTrue(any("pulse" in line for line in self.logs))

    def test_registered_actions(self):
        self.assertIn("pulse", ACTION_REGISTRY.names())
        self.assertIn("set", ACTION_REGISTRY.names())
        self.engine.execute("set", addr="I0.1", value=1)
        self.assertTrue(self.engine.driver.read("I0.1"))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.engine = S7Engine(AppConfig.from_dict({"I0.1": 0}), "fake-test")
        self.api = ApiServer(self.engine, host="127.0.0.1", port=0)
        self.httpd = self.api.make_httpd()
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)

    def _get(self, path):
        return json.loads(urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=3).read())

    def _post(self, path, body=None):
        data = json.dumps(body or {}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=data,
            method="POST",
            headers={"Content-Type": "application/json"},
        )
        return json.loads(urllib.request.urlopen(req, timeout=3).read())

    def test_status_and_index(self):
        status = self._get("/api/status")
        self.assertFalse(status["running"])
        self.assertEqual(len(status["signals"]), 1)
        html = urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=3).read()
        self.assertIn(b"S7", html)

    def test_action_route(self):
        self._post("/api/action/set", {"addr": "I0.1", "value": 1})
        self.assertTrue(self._get("/show")["values"]["I0.1"])
        self.assertIn("GET /api/status", [f"{r.method} {r.path}" for r in ROUTE_REGISTRY.all().values()])

    def test_status_incremental_logs(self):
        """v1.8：since 只返回新日志；后端重启 seq 归零时回退到最近日志。"""
        base = self._get("/api/status")
        seq0 = base["log_seq"]
        for i in range(3):
            self.engine.log(f"line-{i}")
        inc = self._get(f"/api/status?since={seq0}")
        self.assertEqual([item["text"] for item in inc["logs"]], ["line-0", "line-1", "line-2"])
        self.assertEqual(self._get(f"/api/status?since={inc['log_seq']}")["logs"], [])
        self.assertGreaterEqual(len(self._get("/api/status?since=0")["logs"]), 3)
        # 模拟后端重启：客户端 seq 超前于服务端
        with self.api._lock:
            self.api._seq = 0
            self.api._logs.clear()
        self.engine.log("after-restart")
        restarted = self._get(f"/api/status?since={inc['log_seq']}")
        self.assertEqual([item["text"] for item in restarted["logs"]], ["after-restart"])

    def test_pulse_compat_route(self):
        self._get("/pulse?addr=I0.1&count=1&width=0.01")
        time.sleep(0.05)
        self.assertFalse(self._get("/show")["values"]["I0.1"])


class ModbusProtocolTests(unittest.TestCase):
    def setUp(self):
        self.store = ModbusStore()
        self.proto = ModbusProtocol(self.store)

    def test_read_coils_after_write(self):
        self.store.set(ModbusArea.COIL, 0, 1)
        resp = self.proto.handle(bytes([0x01, 0, 0, 0, 1]))
        self.assertEqual(resp[0], 0x01)
        self.assertEqual(resp[1], 1)
        self.assertEqual(resp[2] & 0x01, 1)

    def test_write_single_coil_and_read(self):
        resp = self.proto.handle(struct.pack(">BHH", 0x05, 3, 0xFF00))
        self.assertEqual(resp[0], 0x05)
        self.assertEqual(self.store.get(ModbusArea.COIL, 3), 1)
        resp = self.proto.handle(bytes([0x01, 0, 3, 0, 1]))
        self.assertEqual(resp[2] & 0x01, 1)

    def test_holding_register_write_read(self):
        resp = self.proto.handle(struct.pack(">BHH", 0x06, 2, 0x1234))
        self.assertEqual(resp[0], 0x06)
        resp = self.proto.handle(bytes([0x03, 0, 2, 0, 1]))
        self.assertEqual(resp[0], 0x03)
        self.assertEqual(int.from_bytes(resp[2:4], "big"), 0x1234)

    def test_discrete_and_input_registers(self):
        self.store.set(ModbusArea.DI, 1, 1)
        self.store.set(ModbusArea.IR, 1, 0x007F)
        resp = self.proto.handle(bytes([0x02, 0, 0, 0, 2]))
        self.assertEqual(resp[2] & 0x02, 0x02)
        resp = self.proto.handle(bytes([0x04, 0, 1, 0, 1]))
        self.assertEqual(int.from_bytes(resp[2:4], "big"), 0x007F)

    def test_write_multiple(self):
        request = struct.pack(">BHHB", 0x0F, 0, 3, 1) + bytes([0b00000101])
        resp = self.proto.handle(request)
        self.assertEqual(resp[:5], struct.pack(">BHH", 0x0F, 0, 3))
        self.assertEqual([self.store.get(ModbusArea.COIL, i) for i in range(3)], [1, 0, 1])

        request = struct.pack(">BHHB", 0x10, 0, 2, 4) + struct.pack(">HH", 7, 8)
        resp = self.proto.handle(request)
        self.assertEqual(resp[:5], struct.pack(">BHH", 0x10, 0, 2))
        self.assertEqual([self.store.get(ModbusArea.HR, i) for i in range(2)], [7, 8])

    def test_illegal_function(self):
        self.assertEqual(self.proto.handle(bytes([0x07])), bytes([0x87, 0x01]))


class ModbusDriverTests(unittest.TestCase):
    def setUp(self):
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        cfg = AppConfig.from_dict(
            {
                "server": {"modbus_port": self.port, "bind_ip": "127.0.0.1"},
                "signals": {"COIL0": 0, "HR0": 0},
            }
        )
        self.driver = ModbusDriver(cfg.server, lambda msg: None)
        self.driver.add_signal("COIL0", 0)
        self.driver.add_signal("HR0", 0)
        self.driver.start()

    def tearDown(self):
        self.driver.stop()

    def test_tcp_roundtrip(self):
        sock = socket.create_connection(("127.0.0.1", self.port), timeout=3)
        try:
            sock.sendall(write_single_coil_frame(1, 0, 1))
            frame = sock.recv(256)
            self.assertEqual(frame[7], 0x05)

            sock.sendall(read_coils_frame(1, 0, 1))
            frame = sock.recv(256)
            self.assertEqual(frame[7], 0x01)
            self.assertEqual(frame[9] & 0x01, 1)
        finally:
            sock.close()
        self.assertTrue(self.driver.read("COIL0"))


if __name__ == "__main__":
    unittest.main()

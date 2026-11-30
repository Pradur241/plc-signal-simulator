"""OPC UA 可选驱动测试：asyncua 缺失时跳过需要真实服务端的用例。"""

from __future__ import annotations

import asyncio
import socket
import unittest

from s7sim.config import AppConfig, ServerConfig, SignalDef
from s7sim.drivers import BothDriver
from s7sim.engine import S7Engine
from s7sim.opcua import HAS_ASYNCUA, OpcUaDriver, _variant_for

try:
    from asyncua import Client, ua

    UA_AVAILABLE = True
except ImportError:  # pragma: no cover
    UA_AVAILABLE = False


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class ConfigTests(unittest.TestCase):
    def test_opc_fields_round_trip(self):
        cfg = AppConfig.from_dict(
            {
                "driver": "both",
                "server": {
                    "opc_port": 4841,
                    "opc_namespace": "urn:test:opc",
                },
                "signals": [{"addr": "I0.1", "value": 0}],
            }
        )
        self.assertEqual(cfg.server.opc_port, 4841)
        self.assertEqual(cfg.server.opc_namespace, "urn:test:opc")

    def test_invalid_opc_config(self):
        with self.assertRaises(ValueError):
            AppConfig.from_dict(
                {"server": {"opc_port": 0}, "signals": [{"addr": "I0.1"}]}
            )
        with self.assertRaises(ValueError):
            AppConfig.from_dict(
                {"server": {"opc_namespace": "  "}, "signals": [{"addr": "I0.1"}]}
            )

    def test_both_driver_exposes_opc(self):
        driver = BothDriver(ServerConfig(), lambda msg: None)
        status = driver.protocol_status()
        self.assertIn("opc", status)
        self.assertEqual(status["opc"]["available"], HAS_ASYNCUA)
        self.assertFalse(status["opc"]["running"])
        self.assertIn("opc", driver.describe())

    def test_engine_start_stop_are_dynamic(self):
        engine = S7Engine(
            AppConfig(
                driver="both",
                signals=[SignalDef("I0.1", "in", 0)],
            )
        )
        self.assertIn("opc", engine.protocol_status())
        engine.stop()  # 未启动时应安全返回
        self.assertFalse(any(p["running"] for p in engine.protocol_status().values()))


@unittest.skipUnless(UA_AVAILABLE and HAS_ASYNCUA, "需要 asyncua")
class OpcUaLiveTests(unittest.TestCase):
    def setUp(self):
        self.port = free_port()
        self.logs: list[str] = []
        self.driver = OpcUaDriver(ServerConfig(opc_port=self.port), self.logs.append)
        self.driver.add_signal("I0.1", 0)
        self.driver.add_signal("HR0", 7)
        self.driver.start()

    def tearDown(self):
        self.driver.stop()

    def node(self, client, addr):
        return client.get_node(f"ns={self.driver._ns_index};s={addr}")

    def test_variant_types(self):
        self.assertEqual(_variant_for("I0.1", 1).VariantType, ua.VariantType.Boolean)
        self.assertEqual(_variant_for("HR0", 9).VariantType, ua.VariantType.Int64)

    def test_read_and_client_write(self):
        async def run():
            async with Client(f"opc.tcp://127.0.0.1:{self.port}/") as client:
                self.assertFalse(await self.node(client, "I0.1").read_value())
                self.assertEqual(await self.node(client, "HR0").read_value(), 7)
                await self.node(client, "I0.1").write_value(True)
                await self.node(client, "HR0").write_value(88)
                await asyncio.sleep(0.1)
                self.assertEqual(self.driver.read_value("I0.1"), 1)
                self.assertEqual(self.driver.read_value("HR0"), 88)

        asyncio.run(run())

    def test_engine_write_reflects_in_node(self):
        self.driver.write("I0.1", 1)

        async def run():
            async with Client(f"opc.tcp://127.0.0.1:{self.port}/") as client:
                self.assertTrue(await self.node(client, "I0.1").read_value())

        asyncio.run(run())

    def test_client_write_falls_back_to_bound_driver(self):
        class Stub:
            def __init__(self):
                self.calls = []

            def write(self, addr, value):
                self.calls.append((addr, value))

        stub = Stub()
        self.driver.bind(stub)

        async def run():
            async with Client(f"opc.tcp://127.0.0.1:{self.port}/") as client:
                await self.node(client, "I0.1").write_value(True)
                await asyncio.sleep(0.1)

        asyncio.run(run())
        self.assertIn(("I0.1", 1), stub.calls)


if __name__ == "__main__":
    unittest.main()

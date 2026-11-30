"""客户端调试单元测试：连到项目自己的 S7/Modbus 服务端做真实读写。"""

import concurrent.futures
import time
import unittest

from s7sim.config import AppConfig
import s7sim.drivers  # noqa: F401  触发驱动注册
from s7sim.engine import S7Engine
from s7sim.events import EventBus
from s7sim.probe import ProbeError


class ProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = AppConfig.default()
        cfg.server.port = 11150
        cfg.server.modbus_port = 11550
        cfg.driver = "both"
        cls.engine = S7Engine(cfg, bus=EventBus())
        cls.engine.start_protocol("s7")
        cls.engine.start_protocol("modbus")
        time.sleep(0.3)
        cls.engine.driver.add_signal("M10.0", 0)
        cls.engine.driver.add_signal("HR0", 0)

    @classmethod
    def tearDownClass(cls):
        cls.engine.execute("probe_disconnect")
        cls.engine.stop()

    def test_01_s7_connect_read_write(self):
        r = self.engine.execute("probe_connect", protocol="s7", host="127.0.0.1",
                                port=11150, rack=0, slot=1)
        sid = r["id"]
        try:
            self.assertEqual(r["protocol"], "s7")
            self.assertEqual(self.engine.execute("probe_read", session_id=sid, addr="M10.0")["value"], 0)
            self.engine.execute("probe_write", session_id=sid, addr="M10.0", value=1)
            self.assertEqual(self.engine.execute("probe_read", session_id=sid, addr="M10.0")["value"], 1)
            self.engine.execute("probe_write", session_id=sid, addr="M10.0", value=0)
        finally:
            self.engine.execute("probe_disconnect", session_id=sid)

    def test_02_modbus_connect_read_write(self):
        r = self.engine.execute("probe_connect", protocol="modbus", host="127.0.0.1",
                                port=11550, unit_id=1)
        sid = r["id"]
        try:
            self.assertEqual(r["protocol"], "modbus")
            self.engine.execute("probe_write", session_id=sid, addr="HR0", value=456)
            self.assertEqual(self.engine.execute("probe_read", session_id=sid, addr="HR0")["value"], 456)
            vals = self.engine.execute("probe_read", session_id=sid, addr="HR0", count=3)["values"]
            self.assertEqual(vals[0], 456)
            self.assertEqual(len(vals), 3)
        finally:
            self.engine.execute("probe_disconnect", session_id=sid)

    def test_03_modbus_frames(self):
        r = self.engine.execute("probe_connect", protocol="modbus", host="127.0.0.1",
                                port=11550, unit_id=1)
        sid = r["id"]
        try:
            self.engine.execute("probe_read", session_id=sid, addr="HR0")
            frames = self.engine.execute("probe_frames", session_id=sid)["frames"]
            self.assertGreaterEqual(len(frames), 2)
            self.assertEqual(frames[0]["dir"], "TX")
            self.assertEqual(frames[1]["dir"], "RX")
            self.assertIn("0", frames[0]["hex"])
        finally:
            self.engine.execute("probe_disconnect", session_id=sid)

    def test_04_errors(self):
        s7 = self.engine.execute("probe_connect", protocol="s7", host="127.0.0.1", port=11150)
        mb = self.engine.execute("probe_connect", protocol="modbus", host="127.0.0.1", port=11550)
        try:
            with self.assertRaises(ProbeError):
                self.engine.execute("probe_write", session_id=s7["id"], addr="M10.0", value=2)
            with self.assertRaises(ProbeError):
                self.engine.execute("probe_read", session_id=mb["id"], addr="M10.0")
            with self.assertRaises(ProbeError):
                self.engine.execute("probe_read", session_id="mb-999", addr="HR0")
            with self.assertRaises(ProbeError):
                self.engine.execute("probe_write", session_id=mb["id"], addr="DI0", value=1)
            with self.assertRaises(ProbeError):
                self.engine.execute("probe_connect", protocol="bad", host="127.0.0.1")
        finally:
            self.engine.execute("probe_disconnect")

    def test_05_lifecycle_and_status(self):
        before = self.engine.execute("probe_list")["count"]
        r = self.engine.execute("probe_connect", protocol="s7", host="127.0.0.1", port=11150)
        self.assertEqual(self.engine.execute("probe_list")["count"], before + 1)
        self.assertEqual(len(self.engine.status()["probe_sessions"]), before + 1)
        self.engine.execute("probe_disconnect", session_id=r["id"])
        self.assertEqual(self.engine.execute("probe_list")["count"], before)

    def test_06_concurrent_read_write(self):
        """模拟持续读轮询与手动写并发：会话级串行保证不串帧、不报错。"""
        sid = self.engine.execute("probe_connect", protocol="modbus", host="127.0.0.1",
                                  port=11550, unit_id=1)["id"]
        errors = []
        try:
            def reader():
                for _ in range(20):
                    try:
                        self.engine.execute("probe_read", session_id=sid, addr="HR0")
                    except Exception as exc:
                        errors.append(exc)

            def writer():
                for i in range(20):
                    try:
                        self.engine.execute("probe_write", session_id=sid, addr="HR0", value=i % 100)
                    except Exception as exc:
                        errors.append(exc)

            with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
                futures = [pool.submit(reader) for _ in range(3)] + [pool.submit(writer)]
                for f in futures:
                    f.result()
            self.assertEqual(errors, [])
            self.assertIn(self.engine.execute("probe_read", session_id=sid, addr="HR0")["value"], range(100))
        finally:
            self.engine.execute("probe_disconnect", session_id=sid)


if __name__ == "__main__":
    unittest.main()

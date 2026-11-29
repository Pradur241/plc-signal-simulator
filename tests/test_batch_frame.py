"""批量读写与报文解析的单元测试。"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "vendor"))

from s7sim.config import AppConfig, SignalDef
from s7sim.engine import S7Engine
from s7sim.frame import (
    build_modbus_request,
    build_s7_request,
    hex_to_bytes,
    parse_frame,
)
from s7sim.modbus import ModbusArea


class TestParseFrame(unittest.TestCase):
    """真实抓包样例（经 snap7 客户端 <-> 本项目 S7 Server 代理抓取）。"""

    S7_READ_MK = (
        "03 00 00 1F 02 F0 80 32 01 00 00 00 02 00 0E 00 00 "
        "04 01 12 0A 10 02 00 01 00 00 83 00 00 00"
    )
    S7_WRITE_MK = (
        "03 00 00 24 02 F0 80 32 01 00 00 00 03 00 0E 00 05 "
        "05 01 12 0A 10 02 00 01 00 00 83 00 00 00 00 04 00 08 01"
    )
    S7_READ_DB = (
        "03 00 00 1F 02 F0 80 32 01 00 00 00 04 00 0E 00 00 "
        "04 01 12 0A 10 02 00 01 00 C8 84 00 21 D0"
    )

    def test_s7_read_mk(self):
        r = parse_frame(self.S7_READ_MK)
        self.assertEqual(r["protocol"], "s7")
        self.assertEqual(r["operation"], "read")
        self.assertEqual(r["address"], "M0.0")
        self.assertEqual(r["quantity"], 2)
        self.assertEqual(r["reads"][0]["addr"], "M0.0")

    def test_s7_write_mk_value(self):
        r = parse_frame(self.S7_WRITE_MK)
        self.assertEqual(r["operation"], "write")
        self.assertEqual(r["writes"], [{"addr": "M0.0", "value": 1}])

    def test_s7_read_db_bit_address_decoding(self):
        # 起始位 0x21D0 = 8656 = 1082*8 + 0
        r = parse_frame(self.S7_READ_DB)
        self.assertEqual(r["address"], "DB200.DBX1082.0")
        self.assertEqual(r["db_number"], 200)

    def test_modbus_fc05_write_coil(self):
        frame = build_modbus_request(1, 0x05, 3, value=1)
        r = parse_frame(" ".join(f"{b:02X}" for b in frame))
        self.assertEqual(r["protocol"], "modbus")
        self.assertEqual(r["writes"], [{"addr": "COIL3", "value": 1}])

    def test_modbus_fc06_register_value(self):
        frame = build_modbus_request(1, 0x06, 5, value=300)
        r = parse_frame(" ".join(f"{b:02X}" for b in frame))
        self.assertEqual(r["writes"], [{"addr": "HR5", "value": 300}])

    def test_modbus_fc03_read_request(self):
        frame = build_modbus_request(1, 0x03, 10, count=4)
        r = parse_frame(" ".join(f"{b:02X}" for b in frame))
        self.assertEqual(r["operation"], "read")
        self.assertEqual(r["quantity"], 4)
        self.assertEqual(r["reads"][0], {"addr": "HR10", "count": 4})

    def test_build_s7_roundtrip(self):
        frame = build_s7_request("DB", 200, 1082, 0, size=1, values=b"\x01")
        r = parse_frame(" ".join(f"{b:02X}" for b in frame))
        self.assertEqual(r["address"], "DB200.DBX1082.0")
        self.assertEqual(r["writes"], [{"addr": "DB200.DBX1082.0", "value": 1}])

    def test_hex_formats_and_errors(self):
        self.assertEqual(hex_to_bytes("00:01 ff"), b"\x00\x01\xff")
        with self.assertRaises(ValueError):
            hex_to_bytes("0 1 1")  # 去空格后 3 个字符，奇数长度
        with self.assertRaises(ValueError):
            parse_frame("00 01 00 00 00 06 01 05 00 01 FF FF")  # FC05 非法值


class TestBatchActions(unittest.TestCase):
    def setUp(self):
        cfg = AppConfig.from_dict({
            "driver": "both",
            "signals": [
                {"addr": "I0.1", "name": "input-1", "value": 0},
                {"addr": "Q2.3", "value": 0},
                {"addr": "HR0", "value": 0},
                {"addr": "HR1", "value": 0},
            ],
        })
        self.engine = S7Engine(cfg)

    def test_batch_set_dict_form(self):
        r = self.engine.execute("batch_set", items={"I0.1": 1, "Q2.3": 1})
        self.assertEqual(r["applied"], 2)
        self.assertEqual(r["failed"], 0)
        self.assertEqual(self.engine.status()["signals"][0]["current"], 1)

    def test_batch_set_register_value(self):
        r = self.engine.execute("batch_set", items=[{"addr": "HR0", "value": 300}])
        self.assertEqual(r["applied"], 1)
        hr0 = next(s for s in self.engine.status()["signals"] if s["addr"] == "HR0")
        self.assertEqual(hr0["current"], 300)

    def test_batch_set_partial_failure(self):
        r = self.engine.execute("batch_set", items=[
            {"addr": "I0.1", "value": 1},
            {"addr": "I9.9", "value": 1},
            {"addr": "HR0", "value": 2},  # 位值 2 非法（HR 合法，此项 OK）
        ])
        self.assertEqual(r["failed"], 1)
        self.assertEqual(r["applied"], 2)

    def test_batch_set_atomic_rejects_all(self):
        with self.assertRaises(ValueError):
            self.engine.execute("batch_set", items=[
                {"addr": "I0.1", "value": 1},
                {"addr": "NOT_AN_ADDR", "value": 1},
            ], atomic=True)
        self.assertEqual(self.engine.status()["signals"][0]["current"], 0)

    def test_batch_get_with_protocol_filter(self):
        r = self.engine.execute("batch_get", addrs=["I0.1", "HR0"], protocol="modbus")
        self.assertEqual(r["total"], 1)
        self.assertEqual(r["values"][0]["addr"], "HR0")
        self.assertEqual(r["values"][0]["protocol"], "modbus")

    def test_frame_parse_with_apply(self):
        # 写 HR0 = 123（FC06），回灌到模拟器
        frame = build_modbus_request(1, 0x06, 0, value=123)
        hx = " ".join(f"{b:02X}" for b in frame)
        r = self.engine.execute("frame_parse", hex=hx, apply=True)
        self.assertEqual(r["apply"]["applied"], 1)
        hr0 = next(s for s in self.engine.status()["signals"] if s["addr"] == "HR0")
        self.assertEqual(hr0["current"], 123)

    def test_frame_parse_apply_skips_unknown_addr(self):
        frame = build_modbus_request(1, 0x06, 99, value=7)  # HR99 未配置
        hx = " ".join(f"{b:02X}" for b in frame)
        r = self.engine.execute("frame_parse", hex=hx, apply=True)
        self.assertEqual(r["apply"]["applied"], 0)
        self.assertIn("不在当前信号表", r["apply"]["items"][0]["error"])


if __name__ == "__main__":
    unittest.main()

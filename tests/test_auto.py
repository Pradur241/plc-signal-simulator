"""自动变化规则单元测试：不依赖真实网络。"""

import time
import unittest

from s7sim.auto import AutoManager


class Recorder:
    def __init__(self):
        self.values = {}
        self.events = []
        self.logs = []

    def write(self, addr, value):
        self.values[addr] = value

    def publish(self, topic, **payload):
        self.events.append((topic, payload))

    def log(self, text):
        self.logs.append(text)


class AutoManagerTest(unittest.TestCase):
    def setUp(self):
        self.rec = Recorder()
        self.mgr = AutoManager(self.rec, self.rec.publish, self.rec.log)

    def tearDown(self):
        self.mgr.stop_all()

    def test_toggle_flips_bit(self):
        self.mgr.start("I0.1", "toggle", {"interval_ms": 20})
        time.sleep(0.09)
        self.mgr.stop("I0.1")
        self.assertGreaterEqual(self.rec.values["I0.1"], 0)
        vals = [p["value"] for t, p in self.rec.events if t == "signal"]
        self.assertIn(0, vals)
        self.assertIn(1, vals)
        self.assertTrue(any(p["addr"] == "I0.1" for t, p in self.rec.events))

    def test_counter_on_register(self):
        self.mgr.start(
            "HR0", "counter",
            {"start": 10, "stop": 12, "step": 1, "interval_ms": 20},
        )
        time.sleep(0.12)
        self.mgr.stop("HR0")
        vals = [p["value"] for t, p in self.rec.events if t == "signal"]
        self.assertIn(10, vals)
        self.assertTrue(any(v > 10 for v in vals), f"未见递增: {vals}")
        self.assertTrue(all(10 <= v <= 12 for v in vals), f"越界: {vals}")

    def test_random_in_range(self):
        self.mgr.start("IR0", "random", {"min": 5, "max": 7, "interval_ms": 20})
        time.sleep(0.09)
        self.mgr.stop("IR0")
        vals = [p["value"] for t, p in self.rec.events if t == "signal"]
        self.assertTrue(vals)
        self.assertTrue(all(5 <= v <= 7 for v in vals), f"越界: {vals}")

    def test_counter_rejects_bit_address(self):
        with self.assertRaises(ValueError) as e:
            self.mgr.start("I0.1", "counter", {"interval_ms": 20})
        self.assertIn("仅支持", str(e.exception))

    def test_unknown_rule_rejected(self):
        with self.assertRaises(ValueError):
            self.mgr.start("I0.1", "bogus", {})

    def test_interval_too_small_rejected(self):
        with self.assertRaises(ValueError):
            self.mgr.start("I0.1", "toggle", {"interval_ms": 1})

    def test_duplicate_start_rejected(self):
        self.mgr.start("I0.1", "toggle", {"interval_ms": 50})
        with self.assertRaises(ValueError):
            self.mgr.start("I0.1", "toggle", {"interval_ms": 50})

    def test_stop_all_and_list(self):
        self.mgr.start("I0.1", "toggle", {"interval_ms": 50})
        self.mgr.start("HR0", "counter", {"interval_ms": 50})
        self.assertEqual(len(self.mgr.list()), 2)
        self.assertEqual(self.mgr.stop_all(), 2)
        self.assertEqual(self.mgr.list(), [])
        self.assertFalse(self.mgr.has_active())

    def test_snapshot_fields(self):
        self.mgr.start("I0.1", "toggle", {"interval_ms": 50})
        snap = self.mgr.list()[0]
        for key in ("addr", "rule", "params", "running", "ticks", "last_value", "started_at", "error"):
            self.assertIn(key, snap)
        self.assertTrue(snap["running"])
        self.assertGreaterEqual(snap["ticks"], 1)


if __name__ == "__main__":
    unittest.main()

"""SQLite 事件归档单测：seq 续写、筛选分页、保留清理、HTTP 路由。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

from s7sim.config import AppConfig
from s7sim.engine import S7Engine
from s7sim.events_store import EventStore, infer_fields
from s7sim.server import ApiServer


class EventStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "events.db"
        self.store = EventStore(self.path, max_rows=6, max_days=30)

    def tearDown(self):
        self.store.close()
        self.tmp.cleanup()

    def test_append_and_query(self):
        seqs = [
            self.store.append("S7 Server 已启动 0.0.0.0:102"),
            self.store.append("I0.1 → 1"),
            self.store.append("Modbus TCP 从站启动失败：端口 5020 已被占用"),
            self.store.append("原子写入已回滚：DI2 只读区不可写入"),
        ]
        self.assertEqual(seqs, [1, 2, 3, 4])
        self.assertEqual(self.store.stats()["total"], 4)
        self.assertEqual(self.store.query(level="ERROR")["total"], 2)
        self.assertEqual(self.store.query(level="ACTION")["total"], 1)
        self.assertEqual(self.store.query(q="DI2")["total"], 1)
        first = self.store.query()["events"][0]
        self.assertEqual(first["seq"], 4)
        self.assertEqual(first["time"], first["ts"][11:19])

    def test_seq_resumes_after_reopen(self):
        self.store.append("I0.1 → 1")
        self.store.append("Q2.3 → 1")
        self.store.close()
        reopened = EventStore(self.path)
        self.assertEqual(reopened.seq, 2)
        self.assertEqual(reopened.append("HR0 → 3"), 3)
        reopened.close()

    def test_retain_does_not_reset_seq(self):
        for i in range(20):
            self.store.append(f"写入 I0.{i % 8} = 1")
        self.store._retain_locked()
        self.assertLessEqual(self.store.stats()["total"], 6)
        self.assertEqual(self.store.seq, 20)
        self.assertEqual(self.store.append("Q2.3 → 1"), 21)

    def test_infer_fields_marks_derived(self):
        f = infer_fields("I0.1 → 1")
        self.assertEqual(f["level"], "ACTION")
        self.assertEqual(f["target"], "I0.1")
        self.assertGreater(f["derived_mask"], 0)
        f2 = infer_fields("[engine] 配置已应用")
        self.assertEqual(f2["source"], "ENGINE")
        ok = infer_fields("[batch_set] 写入 2/2 成功，失败 0")
        self.assertEqual(ok["level"], "ACTION")
        self.assertEqual(ok["tag"], "BATCH")

    def test_env_path_prefers_signalforge(self):
        target = Path(self.tmp.name) / "sf.db"
        legacy = Path(self.tmp.name) / "legacy.db"
        with mock.patch.dict(os.environ, {
            "SIGNALFORGE_EVENT_DB": str(target),
            "S7SIM_EVENT_DB": str(legacy),
        }):
            store = EventStore()
            try:
                self.assertEqual(store.path, target)
            finally:
                store.close()

    def test_env_path_legacy_fallback(self):
        legacy = Path(self.tmp.name) / "legacy.db"
        with mock.patch.dict(os.environ, {"S7SIM_EVENT_DB": str(legacy)}):
            os.environ.pop("SIGNALFORGE_EVENT_DB", None)
            store = EventStore()
            try:
                self.assertEqual(store.path, legacy)
            finally:
                store.close()


class ArchiveApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "events.db"
        self.store = EventStore(self.path)
        config = AppConfig.from_dict({"I0.1": 0})
        self.engine = S7Engine(config, "fake-test")
        self.api = ApiServer(self.engine, host="127.0.0.1", port=0, event_store=self.store)
        self.httpd = self.api.make_httpd()
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        self.store.close()
        self.tmp.cleanup()

    def _get(self, path):
        return json.loads(urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}{path}", timeout=3).read())

    def _post(self, path, body=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}",
            data=json.dumps(body or {}).encode(), method="POST",
            headers={"Content-Type": "application/json"})
        return json.loads(urllib.request.urlopen(req, timeout=3).read())

    def test_events_routes(self):
        routes = {r["path"] for r in self._get("/api/routes")["routes"]}
        self.assertIn("/api/events", routes)
        self.assertIn("/api/events/stats", routes)

    def test_log_persists_to_archive(self):
        self._post("/api/action/set", {"addr": "I0.1", "value": 1})
        data = self._get("/api/events?page=1&page_size=10")
        self.assertTrue(data["ok"])
        self.assertEqual(data["total"], 1)
        self.assertIn("I0.1", data["events"][0]["raw_text"])
        stats = self._get("/api/events/stats")
        self.assertEqual(stats["total"], 1)
        self.assertEqual(stats["levels"]["ACTION"], 1)

    def test_status_contract_unchanged(self):
        self._post("/api/action/set", {"addr": "I0.1", "value": 1})
        status = self._get("/api/status")
        self.assertNotIn("ok", status)
        self.assertEqual(status["signals"][0]["current"], 1)
        self.assertIn("logs", status)


if __name__ == "__main__":
    unittest.main()

"""Regression tests for proxy capture ingestion (daily aggregation etc.)."""
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agentlog import config
from agentlog.capture import CAPTURE_DIR, covered_key, ingest_capture, norm_cwd


class TestCapture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agcap_")
        self.old_cap = CAPTURE_DIR
        self.old_root = config.OUTPUT_ROOT
        # These fixtures use fixed old timestamps; disable auto-prune so the
        # prune tests (test_prune.py) own that behaviour exclusively.
        self.old_min = config.MIN_MESSAGES
        config.MIN_MESSAGES = 0
        import agentlog.capture as cap
        cap.CAPTURE_DIR = os.path.join(self.tmp, "capture")
        cap._capture_cache.clear()
        config.OUTPUT_ROOT = os.path.join(self.tmp, "out")
        self.cap = cap
        registry = patch("agentlog.daily.load_agents", return_value=[])
        registry.start()
        self.addCleanup(registry.stop)

    def tearDown(self):
        self.cap.CAPTURE_DIR = self.old_cap
        self.cap._capture_cache.clear()
        config.OUTPUT_ROOT = self.old_root
        config.MIN_MESSAGES = self.old_min
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _turn(self, day, ts, u, a):
        return json.dumps(
            {"ts": ts, "agent": "claude", "cwd": "E:\\lab\\proj", "model": "m",
             "minor": False, "user": u, "assistant": a}, ensure_ascii=False)

    def test_multi_day_aggregation(self):
        d = os.path.join(self.cap.CAPTURE_DIR, "claude")
        os.makedirs(d)
        with open(os.path.join(d, "20261031.jsonl"), "w", encoding="utf-8") as f:
            f.write(self._turn("d1", "2026-10-31T10:00:00+08:00",
                               "第一天的问题", "第一天的回答") + "\n")
        with open(os.path.join(d, "20261101.jsonl"), "w", encoding="utf-8") as f:
            f.write(self._turn("d2", "2026-11-01T22:00:00+08:00",
                               "第二天的问题", "第二天的回答") + "\n")
        state = {}
        ingest_capture(state)
        exp = os.path.join(config.OUTPUT_ROOT, "claude", "lab-proj.md")
        content = open(exp, encoding="utf-8").read()
        self.assertIn("第一天的问题", content)
        self.assertIn("第二天的问题", content)
        ck = covered_key("claude", "E:\\lab\\proj")  # same form as the data
        self.assertIn(ck, state["_capture_covered"])

    def test_minor_skipped_and_covered_rebuilds(self):
        d = os.path.join(self.cap.CAPTURE_DIR, "claude")
        os.makedirs(d)
        fn = os.path.join(d, "20261101.jsonl")
        with open(fn, "w", encoding="utf-8") as f:
            f.write(json.dumps({"ts": "2026-11-01T10:00:00+08:00",
                                "agent": "claude", "cwd": "E:\\p", "minor": True,
                                "user": "x", "assistant": "y"}) + "\n")
        state = {}
        ingest_capture(state)
        self.assertEqual(state["_capture_covered"], {})  # minor 不算覆盖
        os.remove(fn)
        self.cap._capture_cache.clear()
        ingest_capture(state)
        self.assertEqual(state["_capture_covered"], {})  # 数据删光自动解除

    def test_norm_cwd_platform(self):
        if os.name == "nt":
            self.assertEqual(norm_cwd("/home/u/proj/"), "\\home\\u\\proj")
            self.assertEqual(norm_cwd("E:/a/b"), "E:\\a\\b")
        else:
            self.assertEqual(norm_cwd("/home/u/proj/"), "/home/u/proj")
            self.assertEqual(norm_cwd("E:/a/b"), "E:/a/b")

    def test_routed_archive_keeps_native_free_model_turns(self):
        from agentlog.parsers import parse_claude
        path = os.path.join(self.tmp, "native.jsonl")
        rows = [dict(type=role, timestamp=ts, cwd="E:/lab/proj", sessionId="s",
                     message={"role": role, "content": text}) for ts, role, text in [
            ("2026-11-01T10:00:00Z", "user", "API question"),
            ("2026-11-01T10:01:00Z", "assistant", "native duplicate answer"),
            ("2026-11-01T11:00:00Z", "user", "free-model question"),
            ("2026-11-01T11:01:00Z", "assistant", "free-model answer")]]
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(json.dumps(row) for row in rows))
        d = os.path.join(self.cap.CAPTURE_DIR, "claude")
        os.makedirs(d)
        raw = os.path.join(d, "20261101.jsonl")
        with open(raw, "w", encoding="utf-8") as fh:
            fh.write(self._turn("d", "2026-11-01T10:01:05Z", "API question", "preferred API answer"))
        watch = {"agent": "claude", "parser": parse_claude, "globs": [path]}
        with patch("agentlog.daily.load_agents", return_value=[watch]):
            ingest_capture({})
        with open(os.path.join(config.OUTPUT_ROOT, "claude", "lab-proj.md"), encoding="utf-8") as fh:
            text = fh.read()
        self.assertIn("preferred API answer", text)
        self.assertNotIn("native duplicate answer", text)
        self.assertIn("free-model question", text)
        self.assertIn("free-model answer", text)
        group = next(iter(self.cap.collect_capture_groups().values()))
        self.assertEqual(group["source_files"], [os.path.abspath(raw)])
        # Cleanup must use exactly the merged export's fingerprint, not the
        # old raw capture turn count, or the next scan resurrects the file.
        from agentlog.prune import prune_exports
        state = {}
        with patch("agentlog.daily.load_agents", return_value=[watch]):
            ingest_capture(state)
            removed = prune_exports(state, agents=[], include_db=False, min_messages=5, hours=24)
            self.assertEqual(len(removed), 1)
            ingest_capture(state)
        self.assertFalse(os.path.exists(os.path.join(config.OUTPUT_ROOT, "claude", "lab-proj.md")))


if __name__ == "__main__":
    unittest.main()

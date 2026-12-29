"""Runtime log rotation and scan/cleanup state persistence."""
import io
import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

from agentlog import config, daemon
from agentlog.diagnostics import read_log_tail, write_log


class _RuntimeFixture(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "runtime.log"
        log = patch.object(config, "LOG_FILE", str(self.path))
        log.start()
        self.addCleanup(log.stop)


class TestDiagnostics(_RuntimeFixture):
    def test_rotates_and_keeps_recent_lines(self):
        with patch.object(config, "LOG_MAX_BYTES", 260), patch.object(config, "LOG_BACKUP_COUNT", 2):
            for i in range(10):
                write_log("entry-%d " % i + "x" * 80)
        self.assertIn("entry-9", read_log_tail(1))
        self.assertTrue(Path(str(self.path) + ".1").exists())
        self.assertTrue(Path(str(self.path) + ".2").exists())
        self.assertFalse(Path(str(self.path) + ".3").exists())

    def test_logs_traceback_and_process_information(self):
        try:
            raise ValueError("test diagnostic failure")
        except ValueError:
            write_log("[operation] failed", "ERROR", exc_info=True)
        text = read_log_tail()
        self.assertIn("[ERROR] pid=", text)
        self.assertIn("Traceback", text)
        self.assertIn("test diagnostic failure", text)

    def test_busy_old_log_does_not_lose_new_entry(self):
        self.path.write_text("old log\n" * 100, encoding="utf-8")
        errors = io.StringIO()
        with patch.object(config, "LOG_MAX_BYTES", 64), \
                patch("logging.handlers.os.rename", side_effect=PermissionError("old GUI handle")), redirect_stderr(errors):
            write_log("new entry")
        self.assertIn("new entry", read_log_tail())
        self.assertEqual(errors.getvalue(), "")

    def test_pythonw_console_streams_do_not_pin_rotating_runtime_log(self):
        import sys
        from agentlog import winapi
        with patch.object(winapi, "HERE", self.tmp.name), patch.object(sys, "stdout", None), patch.object(sys, "stderr", None):
            winapi.detach_streams()
            output, error = sys.stdout, sys.stderr
            self.assertEqual(Path(output.name).name, "agentlog.console.log")
            self.assertEqual(Path(error.name).name, "agentlog.console.log")
        output.close()
        error.close()


class TestRuntimeState(_RuntimeFixture):
    def setUp(self):
        super().setUp()
        self.state_path = str(Path(self.tmp.name) / "state.json")
        state = patch.object(daemon, "STATE_FILE", self.state_path)
        state.start()
        self.addCleanup(state.stop)

    def test_idle_poll_skips_reads_and_unchanged_scans_skip_writes(self):
        daemon.save_state({"entry": {"size": 1}})
        path = Path(self.tmp.name) / "a.jsonl"
        watches = [{"agent": name, "globs": [str(path.with_name(name + ".jsonl"))]}
                   for name in ("a", "b")]
        with patch.object(daemon, "AGENTS", watches), patch.object(daemon, "CAPTURE_DIR", str(self.path.parent / "capture")), \
                patch.object(daemon, "ingest_capture"), patch.object(daemon, "ingest_jsonl_agent") as ingest, \
                patch.object(daemon, "save_state") as save:
            snapshot = daemon.poll_changes(None)
            self.assertEqual(ingest.call_count, 2)
            with patch.object(daemon, "load_state") as read:
                self.assertIs(daemon.poll_changes(snapshot), snapshot)
                read.assert_not_called()
            path.write_text("{}", encoding="utf-8")
            snapshot = daemon.poll_changes(snapshot)
            self.assertEqual(ingest.call_count, 3)
            self.assertEqual(ingest.call_args.args[0], watches[0])
            Path(self.state_path).write_text('{"external": {"pruned": true}}', encoding="utf-8")
            daemon.poll_changes(snapshot)
            self.assertEqual(ingest.call_count, 5)
            self.assertTrue(ingest.call_args.args[1]["external"]["pruned"])
            save.assert_not_called()

    def test_reset_preserves_prune_markers_and_reads_fresh_state_each_scan(self):
        marker = {"mtime": 1, "size": 2, "pruned": True, "out": None}
        daemon.save_state({"pruned": marker, "render-cache": {"mtime": 2}})
        with patch.object(daemon, "scan_once") as scan:
            daemon.scan_and_save(reset=True)
            self.assertEqual(scan.call_args.args[0], {"pruned": marker})
            daemon.save_state({"new-cleanup": marker})
            daemon.scan_and_save()
            self.assertEqual(scan.call_args.args[0], {"new-cleanup": marker})

    def test_transactions_serialize_concurrent_state_updates(self):
        daemon.save_state({"counter": 0})
        def increment(_):
            for i in range(6):
                with daemon.state_transaction():
                    state = daemon.load_state()
                    state["counter"] += 1
                    daemon.save_state(state)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(increment, range(4)))
        self.assertEqual(daemon.load_state()["counter"], 24)

    def test_failed_atomic_write_preserves_previous_state(self):
        daemon.save_state({"original": True})
        with patch("agentlog.daemon.os.replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                daemon.save_state({"original": False})
        self.assertEqual(json.loads(Path(self.state_path).read_text(encoding="utf-8")), {"original": True})
        self.assertEqual(list(Path(self.tmp.name).glob(".agentlog-state-*")), [])


if __name__ == "__main__":
    unittest.main()

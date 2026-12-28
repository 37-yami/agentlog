"""GUI data / scheduling regressions without creating a desktop window."""
import json
import os
import tempfile
import threading
import unittest
from unittest.mock import MagicMock, patch

from agentlog.gui.app import AgentLogGUI


class TestDesktopServiceStatus(unittest.TestCase):
    def test_stopping_daemon_keeps_start_available(self):
        try:
            from agentlog.gui.qt_app import DesktopWindow
        except ModuleNotFoundError as exc:
            if exc.name == "PyQt6":
                self.skipTest("PyQt6 is optional")
            raise

        window = MagicMock()
        for running in (False, True, False):
            DesktopWindow.status_loaded(window, (123 if running else None, running, running))
            self.assertIsInstance(window.service_description.setText.call_args.args[0], str)
            window.start_button.setEnabled.assert_called_with(not running)
            window.stop_button.setEnabled.assert_called_with(running)


class TestGUISettings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="agentlog-gui-")
        self.addCleanup(self.tmp.cleanup)
        self.path = os.path.join(self.tmp.name, "gui.json")
        self.cfg = patch("agentlog.gui.app.GUI_CFG", self.path)
        self.cfg.start()
        self.addCleanup(self.cfg.stop)
        self.app = AgentLogGUI.__new__(AgentLogGUI)

    def test_non_object_or_broken_settings_are_ignored(self):
        for value in ("[]", "null", "1", "{broken"):
            with open(self.path, "w", encoding="utf-8") as handle:
                handle.write(value)
            self.assertEqual(self.app._load_gui_cfg(), {})

    def test_atomic_save_preserves_other_settings(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            json.dump({"bg_mode": "image", "custom": "kept"}, handle)
        self.app._save_gui_cfg(bg_mode="solid", bg_color="#112233")
        self.assertEqual(self.app._load_gui_cfg(), {
            "bg_mode": "solid", "bg_color": "#112233", "custom": "kept"})
        self.assertFalse(os.path.exists(self.path + ".tmp"))

    def test_failed_replace_keeps_existing_settings(self):
        self.app._save_gui_cfg(bg_mode="image")
        self.app.hint = MagicMock()
        with patch("agentlog.gui.app.os.replace", side_effect=PermissionError):
            self.app._save_gui_cfg(bg_mode="solid")
        self.assertEqual(self.app._load_gui_cfg(), {"bg_mode": "image"})
        self.app.hint.set.assert_called_once()

    def test_non_object_export_does_not_crash_message_count(self):
        with open(self.path, "w", encoding="utf-8") as handle:
            handle.write("[]")
        self.assertEqual(self.app._read_msg_count(self.path, "export.json", 1), "?")


class TestClassicDailySelection(unittest.TestCase):
    def test_multiple_items_are_combined_without_parent_child_duplicates(self):
        from types import SimpleNamespace
        from agentlog.daily import DayConversation, DayReport
        from agentlog.gui.daily_classic import ClassicDailyView
        from agentlog.timeutil import parse_ts
        messages = ((parse_ts("2026-12-08T01:00:00Z"), "user", "question", ""),)
        first = DayConversation("codex", "E:/p", "first", "s1", "local", messages)
        second = DayConversation("workbuddy", "E:/p", "second", "s2", "local", messages)
        report = DayReport("2026-12-08", (first, second))
        tree = MagicMock()
        tree.selection.return_value = ("other", "agent", "child")
        view = SimpleNamespace(report=report, tree=tree, items={
            "agent": report.select(agent="codex"), "child": report.select(conversation=first),
            "other": report.select(conversation=second)})
        self.assertEqual(ClassicDailyView.selected_report(view).conversations, (first, second))
        tree.selection.return_value = ()
        self.assertIsNone(ClassicDailyView.selected_report(view))


class TestSessionView(unittest.TestCase):
    def setUp(self):
        self.app = AgentLogGUI.__new__(AgentLogGUI)
        self.app.root = MagicMock()
        self.app.session_tree = MagicMock()
        self.app.session_tree.get_children.return_value = ()
        self.app.session_empty = MagicMock()
        self.app.sess_agent_var = MagicMock()
        self.app.sess_agent_var.get.return_value = "全部"
        self.app.sess_search_var = MagicMock()
        self.app.sess_search_var.get.return_value = ""
        self.app.sess_agent_menu = MagicMock()
        self.app._apply_session_sort = MagicMock()
        self.app._session_loading = False
        self.app._session_cache = ([
            ("claude", "C:/project", "Notes", "abcdef00", "2026-01-01", "2026-01-02", 10,
             "abcdef00-full-session-id", "C:/project"),
            ("pi", "C:/other", "Plan", "12345678", "2026-01-01", "2026-01-03", 9,
             "12345678-full-session-id", "C:/other"),
        ], ["claude", "pi"])

    def test_filter_uses_cache_and_matches_full_session_id(self):
        self.app.sess_search_var.get.return_value = "abcdef00-full"
        with patch("agentlog.gui.app.collect_sessions") as collect:
            self.app._refresh_sessions()
            collect.assert_not_called()
        self.assertEqual(self.app.session_tree.insert.call_count, 1)
        self.assertEqual(self.app.session_tree.insert.call_args.kwargs["values"][0], "claude")
        self.app._apply_session_sort.assert_called_once()

    def test_missing_agent_filter_resets_before_filtering(self):
        self.app.sess_agent_var.get.return_value = "removed-agent"
        self.app._refresh_sessions()
        self.app.sess_agent_var.set.assert_called_with("全部")
        self.assertEqual(self.app.session_tree.insert.call_count, 2)

    def test_background_loader_delivers_result_on_main_loop(self):
        self.app._session_cache = None
        self.app._refresh_sessions = MagicMock()
        result = ([], [])
        thread_ids = []
        workers = []
        real_thread = threading.Thread

        def collect():
            thread_ids.append(threading.get_ident())
            return result

        def start_thread(**kwargs):
            thread = real_thread(**kwargs)
            workers.append(thread)
            return thread

        with patch("agentlog.gui.app.collect_sessions", side_effect=collect), \
                patch("agentlog.gui.app.threading.Thread", side_effect=start_thread) as constructor:
            self.app._load_sessions_async()
            self.app._load_sessions_async()
            workers[0].join(timeout=2)
            self.assertFalse(workers[0].is_alive())
            self.assertNotEqual(thread_ids, [threading.get_ident()])
            self.assertIsNone(self.app._session_cache)
            constructor.assert_called_once()
            callback = self.app.root.after.call_args.args[1]
            callback()
        self.assertEqual(self.app._session_cache, result)
        self.assertFalse(self.app._session_loading)
        self.app._refresh_sessions.assert_called_once()

    def test_numeric_sort_keeps_unknown_counts_comparable(self):
        del self.app._apply_session_sort
        self.app._sess_sort_col = "msg_count"
        self.app._sess_sort_reverse = True
        self.app.session_tree.get_children.return_value = ("a", "b", "c")
        rows = {"a": 9, "b": 10, "c": "?"}
        self.app.session_tree.item.side_effect = lambda item, key: (
            ("", "", "", "", "", "", rows[item]) if key == "values" else ())
        self.app._apply_session_sort()
        self.assertEqual([call.args[0] for call in self.app.session_tree.move.call_args_list],
                         ["b", "a", "c"])


if __name__ == "__main__":
    unittest.main()

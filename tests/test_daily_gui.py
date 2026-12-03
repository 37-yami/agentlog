"""Daily UI navigation, selection scope, refresh races and file export."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

HAS_QT = importlib.util.find_spec("PyQt6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QDate
    from PyQt6.QtWidgets import QApplication
    from agentlog.daily import DayReport, DayConversation
    from agentlog.timeutil import parse_ts
    from agentlog.gui.qt_app import DesktopWindow


@unittest.skipUnless(HAS_QT, "Qt is optional")
class TestDailyGUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with patch.object(DesktopWindow, "create_tray", lambda w: setattr(w, "tray", None)), \
                patch.object(DesktopWindow, "autostart_enabled", return_value=False):
            self.window = DesktopWindow(self.tmp.name, Path(self.tmp.name) / "settings.json", autoload=False)
        self.page = self.window.daily_page
        self.jobs = []
        def run(name, work, done=None):
            self.jobs.append((name, work, done))
            return True
        self.window.run_job = run

    def tearDown(self):
        self.window.pool.waitForDone()
        self.window._quitting = True
        self.window.close()
        self.window.deleteLater()
        self.app.processEvents()

    def report(self, day=None):
        day = day or self.page.date.date().toString("yyyy-MM-dd")
        ts = parse_ts(day + "T01:00:00Z")
        return DayReport(day, (
            DayConversation("codex", "E:/p", "Task one", "s1", "Codex / vscode", (
                (ts, "user", "question one", ""), (ts, "assistant", "answer one", ""))),
            DayConversation("workbuddy", "E:/p", "Task two", "s2", "local transcript", (
                (ts, "user", "question two", ""),))))

    def load(self):
        self.window.navigate(3)
        self.jobs[-1][2]((self.report(), []))

    def test_navigation_and_agent_conversation_drilldown(self):
        self.load()
        self.assertEqual(self.window.stack.currentIndex(), 2)
        self.assertEqual(self.page.tree.topLevelItemCount(), 2)
        agent = self.page.tree.topLevelItem(0)
        self.assertEqual(agent.text(0), "codex")
        self.page.tree.setCurrentItem(agent.child(0))
        preview = self.page.preview.toPlainText()
        self.assertIn("question one", preview)
        self.assertIn("answer one", preview)
        self.assertNotIn("question two", preview)
        self.assertEqual(self.page.selected_report().question_count, 1)

    def test_search_and_selected_json_export(self):
        self.load()
        self.page.search.setText("question two")
        self.assertEqual(self.page.tree.topLevelItemCount(), 1)
        self.page.scope.setCurrentIndex(1)
        destination = Path(self.tmp.name) / "day.json"
        with patch("agentlog.gui.daily_view.QFileDialog.getSaveFileName", return_value=(str(destination), "JSON (*.json)")):
            self.page.export()
        name, work, done = self.jobs[-1]
        self.assertEqual(name, "daily-export")
        work()
        data = json.loads(destination.read_text(encoding="utf-8"))
        self.assertEqual(data["agents"], ["workbuddy"])
        self.assertEqual(len(data["conversations"]), 1)

    def test_stale_result_cannot_replace_newly_selected_day(self):
        self.window.navigate(3)
        old_report = self.report()
        old_done = self.jobs[-1][2]
        self.page.date.setDate(self.page.date.date().addDays(-1))
        old_done((old_report, []))
        self.assertIsNone(self.page.report)
        self.assertFalse(self.page.export_button.isEnabled())
        self.jobs[-1][2]((self.report(), []))
        self.assertNotEqual(self.page.report.day, old_report.day)


if __name__ == "__main__":
    unittest.main()

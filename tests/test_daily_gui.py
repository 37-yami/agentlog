"""Daily UI navigation, selection scope, refresh races and file export."""
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

HAS_QT = importlib.util.find_spec("PyQt6") is not None
if HAS_QT:
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtCore import QDate, QPoint, Qt
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtWidgets import QDialog, QPlainTextEdit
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

    def load_multi(self):
        from dataclasses import replace
        report = self.report()
        first, other = report.conversations
        extra = [replace(first, title="Task " + str(i), session="s" + str(i), messages=(
                    (first.messages[0][0], "user", "question " + str(i), ""),)) for i in (3, 4)]
        self.window.navigate(3)
        self.jobs[-1][2]((DayReport(report.day, (first, *extra, other)), []))
        self.window.show()
        self.app.processEvents()
        QTest.mouseClick(self.page.multi_select, Qt.MouseButton.LeftButton)
        return [self.page.tree.topLevelItem(0).child(i) for i in range(3)] + [
            self.page.tree.topLevelItem(1).child(0)]

    def click_item(self, item, modifiers=Qt.KeyboardModifier.NoModifier if HAS_QT else None):
        QTest.mouseClick(self.page.tree.viewport(), Qt.MouseButton.LeftButton, modifiers,
                         self.page.tree.visualItemRect(item).center())

    def selected_sessions(self):
        report = self.page.selected_report()
        return [c.session for c in report.conversations] if report else []

    def test_ctrl_toggles_items_and_shift_selects_a_range(self):
        first, middle, last, other = self.load_multi()
        self.assertEqual(self.page.scope.currentIndex(), 1)
        self.click_item(first)
        self.click_item(other, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.selected_sessions(), ["s1", "s2"])
        self.assertFalse(self.page.open_record_button.isEnabled())
        self.click_item(first, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(self.selected_sessions(), ["s2"])
        self.click_item(first)
        self.click_item(last, Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(self.selected_sessions(), ["s1", "s3", "s4"])
        self.page.multi_select.setChecked(False)
        self.assertEqual(self.selected_sessions(), ["s4"])

    def test_drag_box_and_ctrl_box_union(self):
        first, middle, last, other = self.load_multi()
        tree = self.page.tree
        start = QPoint(tree.viewport().width() - 8, tree.visualItemRect(other).bottom() + 35)
        end = QPoint(45, tree.visualItemRect(middle).top() + 2)
        self.assertFalse(tree.indexAt(start).isValid())
        QTest.mousePress(tree.viewport(), Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(tree.viewport(), end)
        self.assertTrue(tree._rubber_band.isVisible())
        QTest.mouseRelease(tree.viewport(), Qt.MouseButton.LeftButton, pos=end)
        self.assertFalse(tree._rubber_band.isVisible())
        self.assertEqual(self.selected_sessions(), ["s3", "s4", "s2"])
        self.click_item(first)
        end.setY(tree.visualItemRect(last).top() + 2)
        QTest.mousePress(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, start)
        QTest.mouseMove(tree.viewport(), end)
        QTest.mouseRelease(tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, end)
        self.assertEqual(self.selected_sessions(), ["s1", "s4", "s2"])

    def test_parent_child_overlap_exports_each_conversation_once(self):
        first, middle, last, other = self.load_multi()
        self.page.tree.clearSelection()
        for item in (first.parent(), first, other):
            item.setSelected(True)
        self.assertEqual(self.selected_sessions(), ["s1", "s3", "s4", "s2"])
        self.assertIn("4", self.page.selection_summary.text())
        for extension in ("json", "txt", "md"):
            destination = Path(self.tmp.name) / ("selected." + extension)
            with patch("agentlog.gui.daily_view.QFileDialog.getSaveFileName",
                       return_value=(str(destination), "")):
                self.page.export()
            self.jobs[-1][1]()
            content = destination.read_text(encoding="utf-8")
            self.assertEqual(content.count("question one"), 1)
            self.assertIn("question two", content)
            self.assertIn("question 3", content)
            if extension == "json":
                self.assertEqual(len(json.loads(content)["conversations"]), 4)

    def test_search_retains_visible_selection_and_never_exports_hidden_children(self):
        first, middle, last, other = self.load_multi()
        self.click_item(first)
        self.click_item(middle, Qt.KeyboardModifier.ControlModifier)
        self.page.search.setText("question 3")
        self.assertEqual(self.selected_sessions(), ["s3"])
        self.page.tree.topLevelItem(0).setSelected(True)
        self.assertEqual(self.selected_sessions(), ["s3"])
        self.page.search.setText("question two")
        self.assertEqual(self.selected_sessions(), [])
        self.assertFalse(self.page.export_button.isEnabled())
        self.page.scope.setCurrentIndex(0)
        self.assertTrue(self.page.export_button.isEnabled())
        self.page.scope.setCurrentIndex(1)
        self.assertFalse(self.page.export_button.isEnabled())
        self.page.tree.topLevelItem(0).setSelected(True)
        self.assertEqual(self.selected_sessions(), ["s2"])

    def test_date_change_clears_batch_and_requires_a_new_selection(self):
        first, middle, last, other = self.load_multi()
        self.click_item(first)
        self.click_item(other, Qt.KeyboardModifier.ControlModifier)
        self.page.date.setDate(self.page.date.date().addDays(-1))
        self.assertIsNone(self.page.selected_report())
        self.assertFalse(self.page.export_button.isEnabled())
        self.jobs[-1][2]((self.report(), []))
        self.assertIsNone(self.page.selected_report())
        self.assertFalse(self.page.export_button.isEnabled())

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

    def test_source_links_double_click_and_conversation_date_switch(self):
        day = self.page.date.date().toString("yyyy-MM-dd")
        previous = self.page.date.date().addDays(-1).toString("yyyy-MM-dd")
        raw = Path(self.tmp.name) / "native.jsonl"
        raw.write_text("raw source", encoding="utf-8")
        archive = Path(self.tmp.name) / "codex" / "p-Task one.md"
        archive.parent.mkdir()
        archive.write_text("complete cross-day conversation", encoding="utf-8")
        c = self.report().conversations[0]
        from dataclasses import replace
        c = replace(c, source_files=(str(raw),), active_dates=(previous, day))
        self.window.navigate(3)
        self.jobs[-1][2]((DayReport(day, (c,)), []))
        child = self.page.tree.topLevelItem(0).child(0)
        self.page.tree.setCurrentItem(child)
        self.window.open_path = MagicMock()
        self.page.tree.itemDoubleClicked.emit(child, 0)
        self.window.open_path.assert_called_once_with(str(archive))
        self.page.open_raw()
        self.window.open_path.assert_called_with(str(raw))
        self.assertEqual(self.page.conversation_dates.count(), 2)
        self.page.conversation_dates.setCurrentText(previous)
        self.assertEqual(self.page.date.date().toString("yyyy-MM-dd"), previous)
        self.assertIsNone(self.page.report)
        self.jobs[-1][2]((DayReport(previous, (c,)), []))
        self.assertIsNotNone(self.page.tree.currentItem().parent())

    def test_cleanup_preview_explains_recent_protected_files_even_when_nothing_eligible(self):
        from agentlog.gui.i18n import LANG
        with patch("agentlog.gui.qt_app.QDialog.exec", return_value=QDialog.DialogCode.Accepted):
            self.window.prune()
        self.assertEqual(self.jobs[-1][0], "prune-preview")
        details = {"candidates": 0, "hours": 24, "min_messages": 5,
                   "skipped": {"recent": 3, "above_threshold": 85}}
        with patch("agentlog.gui.qt_app.QMessageBox.information") as show:
            self.jobs[-1][2](([], details))
        text = show.call_args.args[2]
        self.assertIn("3", text)
        self.assertIn("24", text)
        self.assertIn("85", text)

    def test_runtime_log_view_is_read_only(self):
        from agentlog import config
        log = Path(self.tmp.name) / "runtime.log"
        log.write_text("[prune-summary] recent=3\n", encoding="utf-8")
        with patch.object(config, "LOG_FILE", str(log)):
            self.window.show_logs()
            preview = self.window.log_dialog.findChild(QPlainTextEdit)
            self.assertTrue(preview.isReadOnly())
            self.assertIn("recent=3", preview.toPlainText())
            self.window.log_dialog.close()

    def test_library_and_sessions_filter_by_codex_but_display_client(self):
        from agentlog.export import render
        from agentlog.gui.desktop_data import list_exports
        from agentlog.gui.sessions import Session
        labels = ("Codex CLI", "Codex IDE", "Codex CLI + IDE")
        folder = Path(self.tmp.name) / "codex"
        folder.mkdir()
        messages = [(parse_ts("2026-12-03T01:00:00Z"), "user", "question", "")]
        for i, label in enumerate(labels):
            (folder / (str(i) + ".md")).write_text(
                render("codex", "E:/p", str(i), None, messages,
                       output_format="md", client=label), encoding="utf-8")
        self.window.files_loaded(list_exports(self.tmp.name))
        combo = self.window.agent_filter
        self.assertEqual([combo.itemText(i) for i in range(1, combo.count())], ["codex"])
        combo.setCurrentText("codex")
        table = self.window.file_table
        self.assertEqual({table.item(i, 1).text() for i in range(table.rowCount())}, set(labels))
        table.selectRow(0)
        self.assertIn(table.item(0, 1).text(), self.window.detail_meta.text())

        self.window.navigate(1)
        sessions = [Session(("codex", "E:/p", "task", str(i), "2026-12-03 09:00:00",
                             "2026-12-03 09:00:00", 1, str(i), "E:/p"), client=label)
                    for i, label in enumerate(labels)]
        # Other agent families remain separate filter options and labels.
        sessions.extend((agent, "E:/p", "task", agent, "", "", 1, agent, "E:/p")
                        for agent in ("codebuddy", "workbuddy"))
        self.window.sessions_loaded((sessions, ["codebuddy", "codex", "workbuddy"]))
        self.assertEqual([combo.itemText(i) for i in range(1, combo.count())],
                         ["codebuddy", "codex", "workbuddy"])
        combo.setCurrentText("codex")
        table = self.window.session_table
        self.assertEqual({table.item(i, 1).text() for i in range(table.rowCount())}, set(labels))
        table.selectRow(0)
        self.assertEqual(self.window.detail_badge.text(), "codex")
        self.assertIn(table.item(0, 1).text(), self.window.detail_meta.text())
        self.window.search.setText("Codex IDE")
        self.window.render_current()  # Production search is debounced by a timer.
        self.assertEqual(table.rowCount(), 1)
        self.assertEqual(table.item(0, 1).text(), "Codex IDE")


if __name__ == "__main__":
    unittest.main()

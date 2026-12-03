"""Codex client labels must not change storage or filter families."""
import tempfile
import unittest
from pathlib import Path

from agentlog.clients import export_client
from agentlog.export import render, write_export
from agentlog.gui.desktop_data import filter_exports, list_exports
from agentlog import config
from unittest.mock import patch
from agentlog.timeutil import parse_ts


class TestClientMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.messages = [(parse_ts("2026-12-03T01:00:00Z"), "user", "question", "")]

    def test_all_export_formats_store_client_but_preserve_family(self):
        for fmt in ("md", "txt", "json"):
            path = self.root / ("record." + fmt)
            text = render("codex", "E:/p", "s", self.messages[0][0], self.messages,
                          output_format=fmt, client="Codex IDE")
            path.write_text(text, encoding="utf-8")
            self.assertEqual(export_client(path), "Codex IDE")
            self.assertIn("codex", text)

    def test_filter_stays_codex_while_rows_display_cli_or_ide(self):
        folder = self.root / "codex"
        folder.mkdir()
        for label in ("Codex CLI", "Codex IDE", "Codex CLI + IDE"):
            (folder / (label + ".md")).write_text(render("codex", "E:/p", "s", None, self.messages,
                                                        output_format="md", client=label), encoding="utf-8")
        for agent in ("codebuddy", "workbuddy"):
            (self.root / agent).mkdir()
            (self.root / agent / "other.md").write_text(render(agent, "E:/p", "s", None, self.messages,
                                                             output_format="md"), encoding="utf-8")
        cache = {}
        files = list_exports(self.root, cache)
        selected = filter_exports(files, agent="codex")
        self.assertEqual(len(selected), 3)
        self.assertEqual({f.agent for f in selected}, {"codex"})
        self.assertEqual({f.agent_label for f in selected}, {"Codex CLI", "Codex IDE", "Codex CLI + IDE"})
        self.assertEqual(len(filter_exports(files, agent="workbuddy")), 1)
        self.assertEqual(len(filter_exports(files, agent="codebuddy")), 1)
        self.assertEqual(list_exports(self.root, cache), files)

    def test_existing_exports_gain_client_metadata_without_resurrecting_pruned_groups(self):
        with patch.object(config, "OUTPUT_ROOT", str(self.root)):
            state = {}
            write_export("codex", "E:/p", None, None, self.messages, "s", 1, 1, state, output_formats=["md"])
            self.assertTrue(write_export("codex", "E:/p", None, None, self.messages, "s", 1, 1, state,
                                         output_formats=["md"], client="Codex IDE"))
            self.assertEqual(export_client(self.root / "codex" / "p.md"), "Codex IDE")
            state["s"].update(pruned=True, out=None)
            self.assertFalse(write_export("codex", "E:/p", None, None, self.messages, "s", 1, 1, state,
                                          output_formats=["md"], client="Codex CLI"))


if __name__ == "__main__":
    unittest.main()

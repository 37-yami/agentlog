"""Codex rollout ingestion, deduplication and shared GUI discovery."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from agentlog import config
from agentlog.daemon import collect_jsonl_groups, ingest_jsonl_agent
from agentlog.capture import covered_key
from agentlog.gui.sessions import collect_sessions
from agentlog.parsers import iter_transcripts, parse_codex
from agentlog.parsers import iter_transcript_sources, parse_transcript


class TestCodex(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "rollout.jsonl"
        self.watch = {"agent": "codex", "parser": parse_codex,
                      "globs": [str(self.path), str(self.path)]}

    def write(self, events):
        with self.path.open("w", encoding="utf-8") as fh:
            for kind, payload in events:
                fh.write(json.dumps({"timestamp": "2026-12-03T02:00:00Z",
                                     "type": kind, "payload": payload}) + "\n")
            fh.write('{"incomplete":')  # actively-written rollouts may end here

    def fixture(self):
        return [
            ("session_meta", {"id": "session-1", "cwd": "E:/My Project"}),
            ("response_item", {"type": "message", "role": "developer", "content": "internal"}),
            ("response_item", {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "<environment_context><cwd>E:/My Project</cwd></environment_context>"}]}),
            ("response_item", {"type": "message", "role": "user", "content": "# AGENTS.md instructions for E:/My Project"}),
            ("event_msg", {"type": "user_message", "message": "real question"}),
            ("response_item", {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "real question"}]}),
            ("response_item", {"type": "reasoning", "summary": [
                {"type": "summary_text", "text": "readable summary"}], "encrypted_content": "opaque"}),
            ("response_item", {"type": "function_call", "name": "shell", "arguments": "secret tool"}),
            ("response_item", {"type": "function_call_output", "output": "tool output"}),
            ("event_msg", {"type": "agent_message", "message": "answer"}),
            ("response_item", {"type": "message", "role": "assistant", "phase": "final_answer", "content": [
                {"type": "output_text", "text": "answer"}]}),
        ]

    def test_real_rollout_shape_and_duplicate_event_filter(self):
        self.write(self.fixture())
        cwd, sid, title, start, messages = parse_codex(str(self.path))
        self.assertEqual(cwd, os.path.normpath("E:/My Project"))
        self.assertEqual(sid, "session-1")
        self.assertEqual([(m[1], m[2]) for m in messages],
                         [("user", "real question"), ("assistant", "answer")])
        self.assertEqual(messages[1][3], "readable summary")
        self.assertNotIn("opaque", str(messages))

    def test_old_event_only_rollouts(self):
        self.write([("session_meta", {"id": "old", "cwd": "E:/old"}),
                    ("event_msg", {"type": "user_message", "message": "question"}),
                    ("event_msg", {"type": "agent_reasoning", "text": "private"}),
                    ("event_msg", {"type": "agent_message", "message": "answer"})])
        self.assertEqual([m[2] for m in parse_codex(str(self.path))[4]], ["question", "answer"])

    def test_missing_project_is_not_guessed_from_date_directories(self):
        self.write([("response_item", {"type": "message", "role": "user", "content": "question"})])
        self.assertIsNone(parse_codex(str(self.path))[0])

    def test_gui_and_export_discover_codex_and_custom_agents(self):
        self.write(self.fixture())
        self.assertEqual(list(iter_transcripts(self.watch)), [str(self.path)])
        groups = collect_jsonl_groups(self.watch)
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(next(iter(groups.values()))["msgs"]), 2)
        for agent in ("codex", "another-cli"):
            watch = dict(self.watch, agent=agent)
            with patch("agentlog.gui.sessions.AGENTS", [watch]), \
                    patch("agentlog.gui.sessions.opencode_db_path", return_value=None):
                sessions, agents = collect_sessions()
            self.assertEqual(agents, [agent])
            self.assertEqual(len(sessions), 1)
            self.assertEqual(sessions[0][2], "real question")
            self.assertEqual(sessions[0][6], 2)

    def test_native_scan_keeps_capture_export_for_covered_project(self):
        self.write(self.fixture())
        out = Path(self.tmp.name) / "out"
        (out / "codex").mkdir(parents=True)
        from agentlog.timeutil import path_tail
        capture_export = out / "codex" / (path_tail(os.path.normpath("E:/My Project")) + ".md")
        capture_export.write_text("captured conversation", encoding="utf-8")
        state = {"_capture_covered": {covered_key("codex", "E:/My Project"): True}}
        with patch.object(config, "OUTPUT_ROOT", str(out)):
            ingest_jsonl_agent(self.watch, state)
        self.assertEqual(capture_export.read_text(encoding="utf-8"), "captured conversation")

    def test_cli_wins_mirrored_session_even_if_ide_copy_is_newer(self):
        rows = self.fixture()
        rows[0][1]["source"] = "cli"
        self.write(rows)
        ide = self.root_copy("ide", "session-1", "vscode")
        independent = self.root_copy("independent", "ide-only", "vscode")
        os.utime(ide, (2000000000, 2000000000))
        watch = dict(self.watch, globs=[str(ide), str(self.path), str(independent)])
        paths = list(iter_transcripts(watch))
        self.assertIn(str(self.path), paths)
        self.assertIn(str(independent), paths)
        self.assertNotIn(str(ide), paths)
        with patch("agentlog.gui.sessions.AGENTS", [watch]), \
                patch("agentlog.gui.sessions.opencode_db_path", return_value=None):
            sessions, _ = collect_sessions()
        self.assertEqual(len(sessions), 2)

    def root_copy(self, name, sid, source):
        path = Path(self.tmp.name) / (name + ".jsonl")
        rows = self.fixture()
        rows[0][1].update(id=sid, source=source)
        with path.open("w", encoding="utf-8") as fh:
            for kind, payload in rows:
                fh.write(json.dumps({"timestamp": "2026-12-03T02:00:00Z",
                                     "type": kind, "payload": payload}) + "\n")
        return path

    def test_shared_cli_session_retains_ide_continuation_and_cli_answer_authority(self):
        paths = []
        for source, messages in (("cli", [("q1", "user", "question"), ("a1", "assistant", "CLI answer")]),
                                 ("vscode", [("q1", "user", "question"), ("a1", "assistant", "changed IDE mirror"),
                                             ("q2", "user", "IDE continuation"), ("a2", "assistant", "IDE answer")])):
            path = Path(self.tmp.name) / (source + ".jsonl")
            events = [{"timestamp": "2026-12-03T01:00:00Z", "type": "session_meta", "payload": {
                "id": "shared", "cwd": "E:/p", "source": source}}]
            for i, (mid, role, text) in enumerate(messages):
                events.append({"timestamp": "2026-12-03T01:%02d:00Z" % i, "type": "response_item",
                               "payload": {"type": "message", "id": mid, "role": role, "content": text}})
            path.write_text("\n".join(json.dumps(e) for e in events), encoding="utf-8")
            paths.append(str(path))
        watch = dict(self.watch, globs=paths)
        sources = list(iter_transcript_sources(watch))
        self.assertEqual(len(sources), 1)
        self.assertEqual(sources[0][0], paths[0])
        parsed, client = parse_transcript(watch, sources[0])
        self.assertEqual(client, "Codex CLI + IDE")
        self.assertEqual([m[2] for m in parsed[4]], ["question", "CLI answer", "IDE continuation", "IDE answer"])
        with patch("agentlog.gui.sessions.AGENTS", [watch]), \
                patch("agentlog.gui.sessions.opencode_db_path", return_value=None):
            sessions, agents = collect_sessions(sel_agent="codex")
        self.assertEqual(agents, ["codex"])
        self.assertEqual(len(sessions), 1)
        self.assertEqual(sessions[0].agent_label, "Codex CLI + IDE")
        self.assertEqual(len(sessions[0]), 9)
        self.assertEqual(sessions[0][6], 4)

    def test_conflicting_source_and_originator_are_not_guessed(self):
        rows = self.fixture()
        rows[0][1].update(source="vscode", originator="codex-tui")
        self.write(rows)
        parsed, client = parse_transcript(self.watch, (str(self.path),))
        self.assertEqual(client, "codex")

    def test_user_confirmed_client_override_is_scoped_to_session(self):
        rows = self.fixture()
        rows[0][1].update(source="vscode", originator="codex-tui")
        self.write(rows)
        watch = dict(self.watch, client_overrides={"session-1": "Codex CLI"})
        _parsed, client = parse_transcript(watch, (str(self.path),))
        self.assertEqual(client, "Codex CLI")
        watch["client_overrides"] = {"another-session": "Codex CLI"}
        _parsed, client = parse_transcript(watch, (str(self.path),))
        self.assertEqual(client, "codex")
        watch["client_overrides"] = {"session-1": "unrecognized"}
        _parsed, client = parse_transcript(watch, (str(self.path),))
        self.assertEqual(client, "codex")

    def test_registry_loads_session_client_overrides(self):
        from agentlog.parsers import load_agents
        entry = {"name": "codex", "parser": "codex", "globs": [str(self.path)],
                 "client_overrides": {"session-1": "Codex CLI"}}
        cfg = Path(self.tmp.name) / "agents.json"
        cfg.write_text(json.dumps({"agents": [entry]}), encoding="utf-8")
        with patch("agentlog.parsers.HERE", self.tmp.name):
            watch = next(w for w in load_agents() if w["agent"] == "codex")
        self.assertEqual(watch["client_overrides"], entry["client_overrides"])

    def test_unknown_source_is_not_guessed_as_cli(self):
        self.write(self.fixture())
        parsed, client = parse_transcript(self.watch, (str(self.path),))
        self.assertEqual(client, "codex")


if __name__ == "__main__":
    unittest.main()

"""Calendar boundaries, native IDE sources, fallback captures and exports."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from agentlog.capture import covered_key
from agentlog.daily import archive_paths, collect_day, export_day, render_day, ide_status, DayConversation, DayReport
from agentlog.parsers import parse_claude, parse_codebuddy, parse_codex
from agentlog.timeutil import parse_ts


class TestDaily(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.watches = []
        registry = patch("agentlog.daily.load_agents", side_effect=lambda: self.watches)
        registry.start()
        self.addCleanup(registry.stop)
        captures = patch("agentlog.daily.collect_capture_groups", return_value={})
        self.captures = captures.start()
        self.addCleanup(captures.stop)

    def transcript(self, agent, rows, parser=parse_claude):
        path = self.root / (agent + ".jsonl")
        path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        watch = {"agent": agent, "parser": parser, "globs": [str(path)]}
        self.watches.append(watch)
        return path

    def claude_rows(self):
        return [dict(type=role, timestamp=ts, cwd="E:/project", sessionId="s1",
                     message={"role": role, "content": text})
                for ts, role, text in [
                    ("2026-12-02T15:59:59Z", "user", "Yesterday's question"),
                    ("2026-12-02T16:00:00Z", "assistant", "Midnight answer"),
                    ("2026-12-03T12:00:00+08:00", "user", "Today's question"),
                    ("2026-12-03T15:59:59Z", "assistant", "Last answer today"),
                    ("2026-12-03T16:00:00Z", "user", "Tomorrow's question")]]

    def test_filters_message_time_including_cross_day_sessions_and_offsets(self):
        path = self.transcript("claude", self.claude_rows())
        # File mtime must have no effect on the day's membership.
        import os
        os.utime(path, (0, 0))
        report = collect_day("2026-12-03")
        self.assertEqual(report.agents, ("claude",))
        self.assertEqual(report.message_count, 3)
        self.assertEqual(report.question_count, 1)
        self.assertEqual([m[2] for m in report.conversations[0].messages],
                         ["Midnight answer", "Today's question", "Last answer today"])
        self.assertEqual(collect_day("2026-12-02").message_count, 1)
        self.assertEqual(collect_day("2026-12-04").message_count, 1)
        conversation = report.conversations[0]
        self.assertEqual(conversation.source_files, (str(path.resolve()),))
        self.assertEqual(conversation.active_dates, ("2026-12-02", "2026-12-03", "2026-12-04"))
        self.assertEqual(conversation.time_range, ("2026-12-03 00:00:00", "2026-12-03 23:59:59"))

    def test_reads_workbuddy_desktop_transcripts(self):
        self.transcript("workbuddy", [
            {"type": "session-meta", "sessionId": "wb1", "timestamp": "2026-12-03T01:00:00Z", "meta": {}},
            {"type": "ai-title", "aiTitle": "WorkBuddy task"},
            {"type": "message", "role": "user", "sessionId": "wb1", "cwd": "E:/IDE project",
             "timestamp": "2026-12-03T01:00:00Z", "content": "question"},
            {"type": "reasoning", "content": "private"},
            {"type": "function_call", "arguments": "tool payload"},
            {"type": "function_call_result", "output": "tool output"},
            {"type": "message", "role": "assistant", "timestamp": "2026-12-03T01:00:01Z",
             "content": [{"type": "text", "text": "answer"}]}], parse_codebuddy)
        report = collect_day("2026-12-03")
        self.assertEqual(report.agents, ("workbuddy",))
        self.assertEqual(report.message_count, 2)
        self.assertEqual(report.conversations[0].title, "WorkBuddy task")
        self.assertNotIn("private", render_day(report))
        self.assertNotIn("tool payload", render_day(report))

    def test_proxy_content_wins_while_native_only_turns_and_history_remain(self):
        self.transcript("claude", self.claude_rows())
        self.captures.return_value = {covered_key("claude", "E:/project"): {
            "agent": "claude", "cwd": "E:/project", "msgs": [
                (parse_ts("2026-12-03T15:59:59Z"), "user", "Today's question", ""),
                (parse_ts("2026-12-03T15:59:59Z"), "assistant", "preferred API answer", "")]},
            covered_key("custom-cli", "E:/another"): {
                "agent": "custom-cli", "cwd": "E:/another", "msgs": [
                    (parse_ts("2026-12-03T01:00:00Z"), "assistant", "proxy answer", "")]}}
        report = collect_day("2026-12-03")
        self.assertEqual(report.agents, ("claude", "custom-cli"))
        self.assertEqual(report.message_count, 4)
        self.assertIn("preferred API answer", render_day(report))
        self.assertNotIn("Last answer today", render_day(report))
        self.assertEqual(sum(m[2] == "Today's question" for c in report.conversations for m in c.messages), 1)
        self.assertTrue(report.select(agent="claude").conversations[0].source.startswith("API proxy"))
        self.assertEqual(collect_day("2026-12-02").message_count, 1)

    def test_route_response_after_midnight_preserves_original_question_date(self):
        rows = [dict(type=role, timestamp=ts, cwd="E:/project", sessionId="s1",
                     message={"role": role, "content": text}) for ts, role, text in [
            ("2026-12-03T23:59:00+08:00", "user", "late question"),
            ("2026-12-04T00:01:00+08:00", "assistant", "native answer"),
            ("2026-12-04T00:05:00+08:00", "user", "free-model question"),
            ("2026-12-04T00:06:00+08:00", "assistant", "free-model answer")]]
        self.transcript("opencode", rows)
        self.captures.return_value = {covered_key("opencode", "E:/project"): {
            "agent": "opencode", "cwd": "E:/project", "msgs": [
                (parse_ts("2026-12-04T00:02:00+08:00"), "user", "late question", ""),
                (parse_ts("2026-12-04T00:02:00+08:00"), "assistant", "API answer", "")]}}
        yesterday = collect_day("2026-12-03")
        self.assertEqual(yesterday.message_count, 1)
        following = collect_day("2026-12-04")
        self.assertEqual([m[2] for m in following.conversations[0].messages],
                         ["API answer", "free-model question", "free-model answer"])

    def test_exact_archive_lookup(self):
        self.transcript("claude", self.claude_rows())
        conversation = collect_day("2026-12-03").conversations[0]
        folder = self.root / "archive" / "claude"
        folder.mkdir(parents=True)
        correct = folder / "project-Yesterday's question.md"
        correct.write_text("full multi-day conversation", encoding="utf-8")
        wrong = folder / "project-Yesterday's question-other.md"
        wrong.write_text("unrelated conversation", encoding="utf-8")
        self.assertEqual(archive_paths(conversation, self.root / "archive"), (str(correct),))

    def test_exports_scope_and_every_supported_format(self):
        self.transcript("claude", self.claude_rows())
        self.captures.return_value = {"new-cli|unknown": {
            "agent": "new-cli", "cwd": "(unknown)", "msgs": [
                (parse_ts("2026-12-03T01:00:00Z"), "user", "another agent's question", "private thinking")]}}
        report = collect_day("2026-12-03")
        selected = report.select(agent="new-cli")
        self.assertEqual(selected.message_count, 1)
        for extension in ("md", "txt", "json"):
            path = self.root / ("day." + extension)
            export_day(selected, path)
            content = path.read_text(encoding="utf-8")
            self.assertIn("another agent's question", content)
            self.assertNotIn("Today's question", content)
            self.assertNotIn("private thinking", content)
            if extension == "json":
                parsed = json.loads(content)
                self.assertEqual(parsed["date"], "2026-12-03")
                self.assertEqual(parsed["timezone"], "Asia/Shanghai")
                self.assertEqual(len(parsed["conversations"]), 1)
        self.assertFalse(list(self.root.glob(".agentlog-day-*")))

    def test_markdown_body_headings_stay_under_the_message_for_every_agent(self):
        text = ("## Answer section\n\n### Details\n\n# A top section\n\n"
                "Setext section\n==============\n\nSetext subsection\n---------------\n\n"
                "```markdown\n# literal code heading\n## another literal heading\n```\n\n"
                "~~~text\n## tilde-fenced code\n~~~\n\n    # indented code\n\n\\# escaped heading")
        ts = parse_ts("2026-12-08T01:00:00Z")
        report = DayReport("2026-12-08", tuple(
            DayConversation(agent, "E:/p", "Task " + agent, agent, "local transcript",
                            ((ts, "assistant", text, ""),)) for agent in ("codebuddy", "codex", "opencode")))
        content = render_day(report)
        self.assertNotIn("\n## Answer section", content)
        self.assertNotIn("\n### Details", content)
        self.assertNotIn("Setext section\n====", content)
        self.assertIn("\n##### A top section", content)
        self.assertIn("\n##### Setext section", content)
        self.assertIn("\n###### Setext subsection", content)
        self.assertEqual(content.count("```markdown\n# literal code heading\n## another literal heading\n```"), 3)
        self.assertEqual(content.count("~~~text\n## tilde-fenced code\n~~~"), 3)
        self.assertIn("    # indented code", content)
        self.assertIn("\\# escaped heading", content)
        for agent in report.agents:
            self.assertIn("\n## " + agent + "\n", content)
            self.assertIn("\n### Task " + agent + "\n", content)
        self.assertIn(text, render_day(report, "txt"))
        self.assertEqual(json.loads(render_day(report, "json"))["conversations"][0]["messages"][0]["text"], text)

    def test_unfinished_and_long_code_fences_cannot_break_the_next_message(self):
        from agentlog.daily import _markdown_message
        text = "````markdown\n# literal\n```\n## still code"
        self.assertEqual(_markdown_message(text), text + "\n````")
        text = "~~~\n# literal\n~~~~\n\nReal heading\n------------"
        self.assertEqual(_markdown_message(text), "~~~\n# literal\n~~~~\n\n##### Real heading")

    def test_read_errors_are_visible_and_missing_dates_are_not_guessed(self):
        self.transcript("claude", [{"type": "user", "cwd": "E:/p", "message": {
            "role": "user", "content": "no timestamp"}}])
        self.watches.append({"agent": "broken", "globs": [str(self.root / "claude.jsonl")],
                             "parser": lambda _: (_ for _ in ()).throw(ValueError("bad data"))})
        report = collect_day("2026-12-03")
        self.assertEqual(report.message_count, 0)
        self.assertTrue(any("broken" in w for w in report.warnings))

    def test_empty_day_and_invalid_day(self):
        self.assertEqual(collect_day("2026-12-03").conversations, ())
        with self.assertRaises(ValueError):
            collect_day("not-a-date")
        with self.assertRaises(ValueError):
            collect_day("2026-02-30")
        with self.assertRaises(ValueError):
            collect_day("20261203")

    def test_inaccessible_ide_does_not_break_other_sources(self):
        with patch("agentlog.daily.Path.is_file", side_effect=PermissionError("denied")):
            statuses = ide_status()
        self.assertTrue(any(a == "trae" and s == "unreadable" for a, s, p in statuses))

    def test_repeat_export_skips_temporary_file(self):
        path = self.root / "same.md"
        report = collect_day("2026-12-03")
        export_day(report, path)
        with patch("tempfile.NamedTemporaryFile") as create:
            self.assertEqual(export_day(report, path), str(path))
            create.assert_not_called()

    def test_failed_export_preserves_existing_file(self):
        path = self.root / "existing.md"
        path.write_text("old export", encoding="utf-8")
        with patch("agentlog.daily.os.replace", side_effect=PermissionError("locked")):
            with self.assertRaises(PermissionError):
                export_day(collect_day("2026-12-03"), path)
        self.assertEqual(path.read_text(encoding="utf-8"), "old export")
        self.assertFalse(list(self.root.glob(".agentlog-day-*")))

    def test_mirrored_codex_cli_is_authoritative_and_ide_only_session_is_retained(self):
        paths = []
        for name, sid, source, answer in (("cli", "shared", "cli", "CLI answer"),
                                          ("ide", "shared", "vscode", "mirrored IDE answer"),
                                          ("ide-only", "independent", "vscode", "IDE-only answer")):
            path = self.root / (name + ".jsonl")
            rows = [("session_meta", {"id": sid, "cwd": "E:/project", "source": source}),
                    ("response_item", {"type": "message", "role": "user", "content": "same prompt"}),
                    ("response_item", {"type": "message", "role": "assistant", "content": answer})]
            path.write_text("\n".join(json.dumps({"timestamp": "2026-12-03T02:00:00Z",
                            "type": kind, "payload": payload}) for kind, payload in rows), encoding="utf-8")
            paths.append(str(path))
        self.watches.append({"agent": "codex", "parser": parse_codex, "globs": paths})
        report = collect_day("2026-12-03")
        self.assertEqual(len(report.conversations), 2)
        self.assertEqual(report.question_count, 2)
        content = render_day(report)
        self.assertIn("CLI answer", content)
        self.assertIn("Codex CLI", content)
        self.assertIn("IDE-only answer", content)
        self.assertNotIn("mirrored IDE answer", content)

    def test_ide_continuation_of_cli_session_keeps_its_day_and_source_links(self):
        paths = []
        previous = [("2026-12-02T01:00:00Z", "user", "original question"),
                    ("2026-12-02T01:01:00Z", "assistant", "original answer")]
        continuation = [("2026-12-03T01:00:00Z", "user", "continued in IDE"),
                        ("2026-12-03T01:01:00Z", "assistant", "IDE response")]
        for source, messages in (("cli", previous), ("vscode", previous + continuation)):
            path = self.root / (source + ".jsonl")
            rows = [{"timestamp": previous[0][0], "type": "session_meta",
                     "payload": {"id": "shared", "cwd": "E:/project", "source": source}}]
            rows.extend({"timestamp": ts, "type": "response_item", "payload": {
                "type": "message", "role": role, "content": text}} for ts, role, text in messages)
            path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
            paths.append(str(path))
        self.watches.append({"agent": "codex", "parser": parse_codex, "globs": paths})
        report = collect_day("2026-12-03", agent="codex")
        self.assertEqual(report.agents, ("codex",))
        self.assertEqual(report.message_count, 2)
        c = report.conversations[0]
        self.assertEqual(c.client, "Codex CLI + IDE")
        self.assertEqual(set(c.source_files), set(paths))
        self.assertEqual(c.active_dates, ("2026-12-02", "2026-12-03"))
        self.assertEqual([m[2] for m in c.messages], ["continued in IDE", "IDE response"])
        self.assertEqual(json.loads(render_day(report, "json"))["conversations"][0]["client"], c.client)
        self.assertEqual(collect_day("2026-12-02").message_count, 2)


if __name__ == "__main__":
    unittest.main()

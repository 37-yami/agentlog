"""Regression tests for the per-agent JSONL parsers."""
import json
import os
import tempfile
import unittest

from agentlog.parsers import parse_claude, parse_codebuddy


def write_jsonl(rows):
    fd, path = tempfile.mkstemp(suffix=".jsonl")
    os.close(fd)
    with open(path, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    return path


class TestParseClaude(unittest.TestCase):
    def test_basic_and_ismeta_filter(self):
        p = write_jsonl([
            {"type": "user", "isMeta": True, "cwd": "E:\\p", "sessionId": "s1",
             "timestamp": 1760000000000,
             "message": {"role": "user", "content": "<local-command-caveat>x"}},
            {"type": "user", "cwd": "E:\\p", "sessionId": "s1",
             "timestamp": 1760000000000,
             "message": {"role": "user", "content": "你好"}},
            {"type": "assistant", "cwd": "E:\\p", "sessionId": "s1",
             "timestamp": 1760000001000,
             "message": {"role": "assistant",
                         "content": [{"type": "text", "text": "回答"}]}},
        ])
        try:
            cwd, sid, title, start, msgs = parse_claude(p)
            self.assertEqual(cwd, "E:\\p")
            self.assertEqual(sid, "s1")
            self.assertIsNone(title)
            self.assertEqual(len(msgs), 2)
            self.assertEqual(msgs[0][2], "你好")
        finally:
            os.remove(p)


class TestParseCodebuddy(unittest.TestCase):
    def test_internal_notifications_filtered_but_real_english_and_mixed_text_kept(self):
        noise = [
            '<system-reminder data-role="command-caveat">Caveat: local command</system-reminder>',
            '<command-name>/model</command-name><command-args>high</command-args>',
            '<local-command-stdout>Switched model</local-command-stdout>',
            '<system-reminder data-role="error-recovery">Tool Not Found</system-reminder>',
            '<task-notification><status>completed</status>background output</task-notification>'
            'Use the TaskOutput tool to retrieve unread output. [SYSTEM NOTIFICATION - NOT USER INPUT]',
        ]
        rows = [{"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}],
                 "cwd": "E:/p", "sessionId": "s", "timestamp": 1760000000000} for text in noise]
        rows.extend([
            {"type": "message", "role": "user", "content": "Please explain the algorithm.", "timestamp": 1760000000001},
            {"type": "message", "role": "user", "content": noise[0] + "\n真实问题", "timestamp": 1760000000002},
            {"type": "message", "role": "user", "content": 'Explain <command-name>/model</command-name> in English.', "timestamp": 1760000000003},
            {"type": "message", "role": "assistant", "content": "Answer in English.", "timestamp": 1760000000004},
            {"type": "message", "role": "user", "content": "meta injection", "isMeta": True},
        ])
        p = write_jsonl(rows)
        try:
            messages = parse_codebuddy(p)[4]
            self.assertEqual([m[2] for m in messages], ["Please explain the algorithm.", "真实问题",
                             'Explain <command-name>/model</command-name> in English.', "Answer in English."])
        finally:
            os.remove(p)

    def test_ai_title(self):
        p = write_jsonl([
            {"type": "ai-title", "aiTitle": "Analyze project", "cwd": "E:\\p",
             "sessionId": "c1", "timestamp": 1760000000000},
            {"type": "message", "role": "user", "content": "hi",
             "cwd": "E:\\p", "sessionId": "c1", "timestamp": 1760000000000},
            {"type": "message", "role": "assistant", "content": "ok",
             "cwd": "E:\\p", "sessionId": "c1", "timestamp": 1760000001000},
        ])
        try:
            cwd, sid, title, start, msgs = parse_codebuddy(p)
            self.assertEqual(title, "Analyze project")
            self.assertEqual(len(msgs), 2)
        finally:
            os.remove(p)


if __name__ == "__main__":
    unittest.main()

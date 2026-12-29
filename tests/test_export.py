"""Regression tests for export naming, dedupe and grouping behaviour."""
import json
import os
import shutil
import tempfile
import unittest
from unittest.mock import patch

from agentlog import config, daemon
from agentlog.capture import covered_key
from agentlog.export import write_export
from agentlog.timeutil import parse_ts


class ExportBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="agtest_")
        self.old_root = config.OUTPUT_ROOT
        config.OUTPUT_ROOT = os.path.join(self.tmp, "out")
        # Fixed old timestamps in fixtures: keep prune behaviour out of here.
        self.old_min = config.MIN_MESSAGES
        config.MIN_MESSAGES = 0

    def tearDown(self):
        config.OUTPUT_ROOT = self.old_root
        config.MIN_MESSAGES = self.old_min
        shutil.rmtree(self.tmp, ignore_errors=True)

    def msgs(self):
        return [(parse_ts(1760000000000), "user", "q", ""),
                (parse_ts(1760000001000), "assistant", "a", "")]


class TestWriteExport(ExportBase):
    def test_rebuild_writes_only_missing_format(self):
        args = ("claude", "E:/lab/proj", None, None, self.msgs(), "k", 1.0, 2)
        write_export(*args, {}, output_formats=["md"])
        md = os.path.join(config.OUTPUT_ROOT, "claude", "lab-proj.md")
        os.utime(md, (1000000000, 1000000000))
        with patch.object(daemon, "log") as log:
            self.assertTrue(write_export(*args, {}, output_formats=["md", "json"]))
            self.assertNotIn(".md", log.call_args.args[0])
            self.assertIn(".json", log.call_args.args[0])
            log.reset_mock()
            self.assertFalse(write_export(*args, {}, output_formats=["md", "json"]))
            log.assert_not_called()
        self.assertEqual(os.path.getmtime(md), 1000000000)

    def test_title_names_file(self):
        state = {}
        write_export("claude", "E:\\lab\\proj", None, None, self.msgs(),
                     "k", 1.0, 2, state, title="我的对话",
                     output_formats=["md"])
        self.assertTrue(os.path.exists(
            os.path.join(config.OUTPUT_ROOT, "claude", "lab-proj-我的对话.md")))

    def test_sid_suffix(self):
        state = {}
        write_export("claude", "E:\\lab\\proj", "ses_abcdef12", None,
                     self.msgs(), "k", 1.0, 2, state, output_formats=["md"])
        self.assertTrue(os.path.exists(
            os.path.join(config.OUTPUT_ROOT, "claude",
                         "lab-proj-abcdef12.md")))

    def test_dedupe_on_mtime_size(self):
        state = {}
        self.assertTrue(write_export("claude", "E:\\x", None, None,
                                     self.msgs(), "k", 1.0, 2, state,
                                     output_formats=["md"]))
        self.assertFalse(write_export("claude", "E:\\x", None, None,
                                      self.msgs(), "k", 1.0, 2, state,
                                      output_formats=["md"]))
        self.assertFalse(write_export("claude", "E:\\x", None, None,
                                     self.msgs(), "k", 2.0, 2, state,
                                     output_formats=["md"]))
        changed = self.msgs()
        changed[-1] = (changed[-1][0], "assistant", "b", "")
        self.assertTrue(write_export("claude", "E:\\x", None, None,
                                     changed, "k", 3.0, 2, state,
                                     output_formats=["md"]))


class TestGrouping(ExportBase):
    def setUp(self):
        super().setUp()
        self.home = os.path.join(self.tmp, "home")
        self.proj = os.path.join(self.home, ".claude", "projects", "e-lab-proj")
        os.makedirs(self.proj)

    def _session(self, name, rows):
        with open(os.path.join(self.proj, name), "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    def claude_rows(self, sid, q, a, ts=1760000000000):
        return [
            {"type": "user", "cwd": "E:\\lab\\proj", "sessionId": sid,
             "timestamp": ts, "message": {"role": "user", "content": q}},
            {"type": "assistant", "cwd": "E:\\lab\\proj", "sessionId": sid,
             "timestamp": ts + 1000,
             "message": {"role": "assistant",
                         "content": [{"type": "text", "text": a}]}},
        ]

    def test_same_title_merges_probe_skipped(self):
        # fork 复制历史(同首条 user、同时间戳) + 新对话(不同首条) -> 两组文件
        self._session("aaa.jsonl", self.claude_rows("aaa", "帮我分析", "好的"))
        self._session("bbb.jsonl", self.claude_rows("bbb", "帮我分析", "好的"))
        self._session("ccc.jsonl", self.claude_rows("ccc", "另一个问题", "另答"))
        # 探测会话: "Reply with exactly: ..." 模式 -> 跳过
        self._session("ddd.jsonl", self.claude_rows("ddd", "Reply with exactly: OK", "OK"))
        from agentlog.parsers import parse_claude
        watch = {"agent": "claude", "parser": parse_claude,
                 "globs": [os.path.join(self.home, ".claude", "projects",
                                        "**", "*.jsonl")]}
        state = {}
        daemon.ingest_jsonl_agent(watch, state)
        cdir = os.path.join(config.OUTPUT_ROOT, "claude")
        files = sorted(os.listdir(cdir))
        # 一组: 帮我分析(aaa+bbb 合并), 一组: 另一个问题; 探测无文件
        self.assertEqual(files, ["lab-proj-另一个问题.md", "lab-proj-帮我分析.md"])
        merged = open(os.path.join(cdir, "lab-proj-帮我分析.md"),
                      encoding="utf-8").read()
        self.assertEqual(merged.count("User"), 1)  # fork 去重

    def test_capture_covered_suppresses(self):
        self._session("aaa.jsonl", self.claude_rows("aaa", "帮我分析", "好的"))
        from agentlog.parsers import parse_claude
        watch = {"agent": "claude", "parser": parse_claude,
                 "globs": [os.path.join(self.home, ".claude", "projects",
                                        "**", "*.jsonl")]}
        state = {"_capture_covered": {covered_key("claude", "E:\\lab\\proj"): True}}
        daemon.ingest_jsonl_agent(watch, state)
        cdir = os.path.join(config.OUTPUT_ROOT, "claude")
        self.assertFalse(os.path.isdir(cdir))  # 不导出

    def test_parent_dir_prefix_never_deletes_child_exports(self):
        # 会话跑在父目录 E:\other\project 时, 其 prefix("other-project") 与
        # 子项目文件名前缀重叠 - cleanup 绝不能删除子项目的导出(写删死循环 bug)
        from agentlog.export import cleanup_exports
        cdir = os.path.join(config.OUTPUT_ROOT, "claude")
        os.makedirs(cdir)
        victims = ["other-project-Invoiceeee-主对话.md",
                   "other-project-agentlog-项目分析.md",
                   "other-project-003ae916.md"]  # 旧 per-session 格式(应删)
        for fn in victims[:-1]:
            open(os.path.join(cdir, fn), "w", encoding="utf-8").write("child")
        open(os.path.join(cdir, victims[-1]), "w", encoding="utf-8").write("old")
        # 父目录项目 cleanup: keep 只有它自己的 stem
        cleanup_exports("claude", "E:\\other\\project",
                        {"other-project-父会话"})
        left = sorted(os.listdir(cdir))
        # 子项目 titled 文件保留; 8hex 散文件被删(旧格式, 归父项目也无害:
        # 属于子项目的 8hex 文件由子项目自己的 cleanup 处理, 这里 prefix
        # 匹配的 8hex 属于 E:\other\project 自身的旧导出)
        self.assertIn("other-project-Invoiceeee-主对话.md", left)
        self.assertIn("other-project-agentlog-项目分析.md", left)


if __name__ == "__main__":
    unittest.main()

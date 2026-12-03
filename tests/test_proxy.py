"""End-to-end HTTP relay and capture tests; all upstreams stay on loopback."""
import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import agentlog_proxy as proxy


class Upstream(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        self.server.requests.append((self.path, dict(self.headers), body))
        status, ctype, data = self.server.reply
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Upstream", "kept")
        self.end_headers()
        # Split UTF-8 and SSE separators across transport chunks.
        for i in range(0, len(data), 7):
            self.wfile.write(data[i:i + 7])
            self.wfile.flush()


class TestProxy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.routes_file = os.path.join(self.tmp.name, "routes.json")
        self.route_patch = patch.object(proxy, "ROUTES_FILE", self.routes_file)
        self.route_patch.start()
        self.addCleanup(self.route_patch.stop)
        self.record = patch.object(proxy, "record_turn").start()
        self.addCleanup(patch.stopall)
        self.upstream = self.start_server(Upstream)
        self.upstream.requests = []
        self.server = self.start_server(proxy.ProxyHandler)
        self.configure()

    def start_server(self, handler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .01})
        thread.start()
        def close():
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
        self.addCleanup(close)
        return server

    def configure(self, prefix="", cwd="E:/fallback"):
        with open(self.routes_file, "w", encoding="utf-8") as fh:
            json.dump({"routes": {"new-cli": {
                "upstream": "http://127.0.0.1:%d%s" % (self.upstream.server_port, prefix),
                "cwd": cwd}}}, fh)

    def request(self, path, request, reply, ctype="application/json", status=200, headers=None):
        data = reply if isinstance(reply, bytes) else json.dumps(reply).encode()
        self.upstream.reply = status, ctype, data
        body = json.dumps(request, ensure_ascii=False).encode("utf-8")
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request("POST", path, body, headers or {"Authorization": "Bearer test"})
            response = conn.getresponse()
            received = response.read()
            self.assertEqual(response.status, status)
            self.assertEqual(received, data)  # byte-for-byte relay, including SSE
            self.assertEqual(response.getheader("X-Upstream"), "kept")
        finally:
            conn.close()
        # Recording finishes just after the terminating chunk is sent.
        # A second request is unnecessary; join the request handler via a barrier.
        return body

    def wait_record(self):
        # Wait only for the in-process recording callback, never a fixed sleep.
        self.assertTrue(self.recorded.wait(2), "capture did not finish")
        return self.record.call_args.args

    def capture(self):
        self.recorded = threading.Event()
        self.record.side_effect = lambda *args: self.recorded.set()

    def test_responses_buffered_and_gateway_prefix(self):
        self.capture()
        self.configure("/gateway")
        request = {"input": [{"role": "user", "content": [
            {"type": "input_text", "text": "<cwd>E:/My Project</cwd>"}]},
            {"role": "user", "content": "question"}], "model": "test"}
        reply = {"output": [{"type": "reasoning", "summary": []},
                            {"type": "message", "role": "assistant", "content": [
                                {"type": "output_text", "text": "answer"}]}]}
        body = self.request("/new-cli/v1/responses?flag=yes", request, reply)
        agent, cwd, user, answer, model, minor = self.wait_record()
        self.assertEqual((agent, user, answer, model, minor),
                         ("new-cli", "question", "answer", "test", False))
        self.assertEqual(cwd, proxy.norm_cwd("E:/My Project"))
        path, headers, actual = self.upstream.requests[-1]
        self.assertEqual(path, "/gateway/v1/responses?flag=yes")
        self.assertEqual(headers["Authorization"], "Bearer test")
        self.assertEqual(actual, body)

    def test_streaming_protocols_preserve_bytes_and_filter_tools_and_thoughts(self):
        cases = [
            ("/responses", {"input": "question"}, [
                {"type": "response.reasoning_summary_text.delta", "delta": "private"},
                {"type": "response.output_text.delta", "delta": "你"},
                {"type": "response.output_text.delta", "delta": "好"},
                {"type": "response.output_text.done", "text": "你好"},
                {"type": "response.completed", "response": {"output": [
                    {"type": "message", "content": [{"type": "output_text", "text": "你好"}]}]}}]),
            ("/v1/messages", {"messages": [{"role": "user", "content": "question"}]}, [
                {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "private"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "你好"}},
                {"type": "message_stop"}]),
            ("/v1/chat/completions", {"messages": [{"role": "user", "content": "question"}]}, [
                {"choices": [{"delta": {"reasoning_content": "private"}}]},
                {"choices": [{"delta": {"content": "你好"}}]}]),
            ("/v1beta/models/gemini:streamGenerateContent?alt=sse", {
                "contents": [{"role": "user", "parts": [{"text": "question"}]}]}, [
                {"candidates": [{"content": {"parts": [{"text": "private", "thought": True}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "你好"}, {"functionCall": {}}]}}]}]),
        ]
        for path, request, events in cases:
            with self.subTest(path=path):
                self.record.reset_mock()
                self.capture()
                data = b"".join(b"event: update\r\ndata: " + json.dumps(e, ensure_ascii=False).encode()
                                + b"\r\n\r\n" for e in events)
                data += b"data: [DONE]"  # final event without a newline
                self.request("/new-cli" + path, request, data, "text/event-stream")
                args = self.wait_record()
                self.assertEqual((args[2], args[3], args[5]), ("question", "你好", False))
                self.record.assert_called_once()

    def test_short_buffered_conversations_are_kept(self):
        cases = [
            ("/v1/messages", {"messages": [{"role": "user", "content": "hi"}]},
             {"content": [{"type": "text", "text": "hello"}]}),
            ("/v1/chat/completions", {"messages": [{"role": "user", "content": "hi"}]},
             {"choices": [{"message": {"content": "hello"}}]}),
            ("/v1beta/models/gemini:generateContent?key=test", {
                "contents": [{"parts": [{"text": "hi"}]}]},
             {"candidates": [{"content": {"parts": [{"text": "hello"}]}}]}),
        ]
        for path, request, reply in cases:
            with self.subTest(path=path):
                self.capture()
                self.request("/new-cli" + path, request, reply)
                args = self.wait_record()
                self.assertEqual((args[2], args[3], args[5]), ("hi", "hello", False))

    def test_header_cwd_overrides_prompt_and_is_not_forwarded(self):
        self.capture()
        self.request("/new-cli/responses", {"input": "hi", "cwd": "E:/request"},
                     {"output_text": "hello"}, headers={"X-Agentlog-Cwd": "E%3A%2FMy%20Project"})
        self.assertEqual(self.wait_record()[1], "E:/My Project")
        self.assertNotIn("X-Agentlog-Cwd", self.upstream.requests[-1][1])

    def test_route_changes_apply_without_restart(self):
        for prefix, cwd in (("/first", "E:/first"), ("/second", "E:/second")):
            self.capture()
            self.configure(prefix, cwd)
            self.request("/new-cli/responses", {"input": "hi"}, {"output_text": "hello"})
            self.assertEqual(self.wait_record()[1], cwd)
            self.assertEqual(self.upstream.requests[-1][0], prefix + "/responses")

    def test_unknown_paths_and_errors_are_forwarded_without_capture(self):
        self.request("/new-cli/v1/other", {}, {"unchanged": True})
        self.request("/new-cli/v1/responses", {"input": "hi"}, {"error": "retry"}, status=429)
        self.record.assert_not_called()

    def test_explicit_localhost_route_works_for_unregistered_agents(self):
        self.capture()
        self.request("/other-cli/localhost:%d/v1/responses" % self.upstream.server_port,
                     {"input": "hi"}, {"output_text": "hello"})
        self.assertEqual(self.wait_record()[0], "other-cli")

    def test_invalid_agent_does_not_create_capture_paths(self):
        conn = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        try:
            conn.request("GET", "/../v1/responses")
            response = conn.getresponse()
            self.assertEqual(response.status, 400)
            response.read()
        finally:
            conn.close()
        self.record.assert_not_called()

    def test_intermediate_tool_steps_are_forwarded_without_qa_capture(self):
        cases = [
            ("/v1/chat/completions", {"choices": [{"finish_reason": "tool_calls", "message": {
                "content": "I will inspect files", "tool_calls": [{"id": "t"}]}}]}),
            ("/v1/messages", {"stop_reason": "tool_use", "content": [
                {"type": "text", "text": "I will inspect files"}, {"type": "tool_use"}]}),
            ("/v1/responses", {"output": [{"type": "function_call", "name": "shell"}]}),
        ]
        for path, reply in cases:
            self.request("/new-cli" + path, {"input": "question"}, reply)
        self.record.assert_not_called()
        stream = proxy._OpenAIStream()
        stream.feed_event({"choices": [{"delta": {"tool_calls": [{"id": "t"}]}}]})
        self.assertTrue(stream.tool_turn)


if __name__ == "__main__":
    unittest.main()

# -*- coding: utf-8 -*-
# agentlog local proxy.
#
# Sits between CLI agents and their model APIs. The agent is pointed at
# http://127.0.0.1:<port>/<agent>[/<upstream-host>] and every request and
# response is forwarded unchanged while one turn (user prompt + assistant
# reply) is appended to capture/<agent>/<YYYYMMDD>.jsonl, normalized.
#
# Routing:
#   /<agent>/<host>/<api-path>  -> forward to https://<host>/<api-path>
#   /<agent>/<api-path>         -> forward to the agent default upstream
#                                  (DEFAULT_UPSTREAMS), 404 if none.
#
# Recording covers:
#   Anthropic  POST .../v1/messages          (stream + non-stream)
#   OpenAI     POST .../v1/chat/completions  (stream + non-stream)
#   Responses POST .../responses            (stream + non-stream)
#   Gemini    POST ...:generateContent / ...:streamGenerateContent
# Everything else is forwarded untouched. Stdlib only.
#
# Standalone:  python agentlog_proxy.py [port]
# Or run inside the agentlog daemon (started in a thread automatically).
import http.client
import json
import os
import re
import ssl
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit, urlunsplit

from agentlog.extract import extract_text
from agentlog.diagnostics import write_log

HERE = os.path.dirname(os.path.abspath(__file__))
CAPTURE_DIR = os.path.join(HERE, "capture")
PROXY_PORT = int(os.environ.get("AGENTLOG_PROXY_PORT", "8765"))

# Per-agent default upstream hosts (used when the URL has no host segment).
# Use the /<agent>/<host>/... URL form for relays or non-default providers.
DEFAULT_UPSTREAMS = {
    "claude": "api.anthropic.com",
    "codebuddy": None,
    "opencode": None,
    "pi": None,
    "codex": "api.openai.com",
    "gemini": "generativelanguage.googleapis.com",
}

HOST_RE = re.compile(r"^[A-Za-z0-9._-]+(:\d+)?$")
AGENT_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")
ROUTES_FILE = os.path.join(HERE, "routes.json")
# Working directory as stated by the agent inside its system prompt
# (Claude Code style "Working directory: E:\path", markdown headings and
# <cwd> tags included).
CWD_RE = re.compile(
    r"(?:Working directory|Current (?:working )?directory|工作目录)"
    r"[:：]\s*[\"'`]?([A-Za-z]:[^\r\n\"'`<>]*|/[^\r\n\"'`<>]*)"
)
CWD_TAG_RE = re.compile(r"<cwd>([^<\r\n]+)</cwd>")

_write_lock = threading.Lock()


def load_routes():
    """Named upstreams can chain to an existing gateway, with any URL prefix.

    Read on each request so adding an agent does not require a daemon restart.
    Credentials stay in the CLI; this file contains only routing information.
    """
    try:
        with open(ROUTES_FILE, encoding="utf-8") as fh:
            routes = json.load(fh)["routes"]
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError("invalid routes.json") from exc
    if not isinstance(routes, dict):
        raise ValueError("routes.json: routes must be an object")
    return routes


def norm_cwd(s):
    """Normalize a working-directory string so the same project always maps
    to the same key regardless of separator style ('E:/a/b' vs 'E:\\a\\b')
    or a trailing slash. Platform-aware: POSIX paths keep forward slashes.
    Keep agentlog.norm_cwd in sync."""
    if not s:
        return s
    if os.name == "nt":
        s = s.replace("/", "\\")
        s = os.path.normpath(s)
        return s.rstrip("\\")
    s = os.path.normpath(s)
    return s


# ---------------------------------------------------------------------------
# capture store
# ---------------------------------------------------------------------------
def _extract_cwd(body):
    # Best-effort working directory from the request payload.
    texts = []
    sysv = body.get("system")
    if isinstance(sysv, str):
        texts.append(sysv)
    elif isinstance(sysv, list):
        for b in sysv:
            if isinstance(b, dict) and b.get("text"):
                texts.append(str(b["text"]))
    for key in ("instructions",):
        if isinstance(body.get(key), str):
            texts.append(body[key])
    for m in _request_messages(body):
        if isinstance(m, dict) and m.get("role") in ("system", "developer", "user"):
            c = m.get("content")
            if isinstance(c, str):
                texts.append(c)
            elif isinstance(c, list):
                for b in c:
                    if isinstance(b, dict) and b.get("text"):
                        texts.append(str(b["text"]))
    system_instruction = body.get("systemInstruction") or {}
    texts.extend(b["text"] for b in system_instruction.get("parts", [])
                 if isinstance(b, dict) and isinstance(b.get("text"), str))
    metadata = body.get("metadata") or {}
    explicit = body.get("cwd") or metadata.get("cwd")
    if isinstance(explicit, str) and explicit.strip():
        return norm_cwd(explicit.strip())
    for t in reversed(texts):
        m = CWD_TAG_RE.search(t) or CWD_RE.search(t)
        if m:
            return norm_cwd(m.group(1).strip())
    return None


def _request_messages(body):
    messages = body.get("messages")
    if messages is None:
        messages = body.get("input")
    if isinstance(messages, str):
        return [{"role": "user", "content": messages}]
    if messages is None and isinstance(body.get("contents"), list):
        return [{"role": m.get("role", "user"), "content": m.get("parts", [])}
                for m in body["contents"] if isinstance(m, dict)]
    return messages if isinstance(messages, list) else []


def _last_user_text(body):
    for m in reversed(_request_messages(body)):
        if not isinstance(m, dict) or m.get("role") != "user":
            continue
        c = m.get("content")
        if isinstance(c, str):
            return c.strip()
        if isinstance(c, list):
            parts = [b.get("text", "") for b in c
                     if isinstance(b, dict) and b.get("type") in ("text", "input_text")]
            t = "\n".join(p for p in parts if p).strip()
            if t:
                return t
    return ""


def record_turn(agent, cwd, user_text, assistant_text, model, minor):
    # Append one normalized Q/A turn to capture/<agent>/<YYYYMMDD>.jsonl.
    if not AGENT_RE.fullmatch(agent) or (not user_text and not assistant_text):
        return
    try:
        adir = os.path.join(CAPTURE_DIR, agent)
        os.makedirs(adir, exist_ok=True)
        day = datetime.now().strftime("%Y%m%d")
        ev = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "agent": agent,
            "cwd": cwd,
            "model": model,
            "minor": bool(minor),
            "user": user_text,
            "assistant": assistant_text,
        }
        line = json.dumps(ev, ensure_ascii=False) + "\n"
        with _write_lock:
            with open(os.path.join(adir, day + ".jsonl"), "a", encoding="utf-8") as fh:
                fh.write(line)
        write_log("[capture-write] agent=%s cwd=%s user_chars=%d assistant_chars=%d" % (
            agent, cwd or "(unknown)", len(user_text), len(assistant_text)))
    except OSError:
        write_log("[capture-write-error] agent=" + agent, "ERROR", exc_info=True)


# ---------------------------------------------------------------------------
# response body parsers (accumulate while streaming through)
# ---------------------------------------------------------------------------
class _AnthropicStream(object):
    def __init__(self):
        self.text = []
        self.done = False
        self.tool_turn = False

    def feed_event(self, data):
        etype = data.get("type")
        if etype == "content_block_start" and (data.get("content_block") or {}).get("type") == "tool_use":
            self.tool_turn = True
        if etype == "content_block_delta":
            d = data.get("delta") or {}
            if d.get("type") == "text_delta" and d.get("text"):
                self.text.append(d["text"])
        elif etype == "message_stop":
            self.done = True

    def result(self):
        return "".join(self.text)


class _OpenAIStream(object):
    def __init__(self):
        self.text = []
        self.done = False
        self.tool_turn = False

    def feed_event(self, data):
        if data.get("choices"):
            d = (data["choices"][0] or {}).get("delta") or {}
            if d.get("tool_calls") or d.get("function_call"):
                self.tool_turn = True
            if d.get("content"):
                self.text.append(d["content"])
            if data["choices"][0].get("finish_reason"):
                self.done = True

    def result(self):
        return "".join(self.text)


class _ResponsesStream(object):
    def __init__(self):
        self.parts = {}
        self.final = None
        self.done = False
        self.tool_turn = False

    def feed_event(self, data):
        kind = data.get("type")
        if kind in ("response.output_item.added", "response.output_item.done"):
            self.tool_turn = self.tool_turn or (data.get("item") or {}).get("type") in _EXTERNAL_CALL_TYPES
        key = (data.get("output_index", 0), data.get("content_index", 0))
        if kind == "response.output_text.delta":
            self.parts[key] = self.parts.get(key, "") + data.get("delta", "")
        elif kind == "response.output_text.done":
            self.parts[key] = data.get("text", self.parts.get(key, ""))
        elif kind == "response.completed":
            response = data.get("response") or {}
            self.tool_turn = self.tool_turn or _tool_response(response)
            if "output" in response or "output_text" in response:
                self.final = _parse_responses_response(response)
            self.done = True

    def result(self):
        if self.final is not None:
            return self.final
        return "".join(self.parts[k] for k in sorted(self.parts))


class _GeminiStream(object):
    def __init__(self):
        self.text = []
        self.tool_turn = False

    def feed_event(self, data):
        self.tool_turn = self.tool_turn or _tool_response(data)
        self.text.append(_parse_gemini_response(data))

    def result(self):
        return "".join(self.text)


def _parse_anthropic_request(body):
    # A short tools-free request can be a real conversation. Keep it.
    minor = False
    return (_last_user_text(body), _extract_cwd(body),
            body.get("model"), minor)


def _parse_anthropic_response(body):
    parts = [b.get("text", "") for b in body.get("content") or []
             if isinstance(b, dict) and b.get("type") == "text"]
    return "".join(p for p in parts if p).strip()


def _parse_openai_request(body):
    cwd = _extract_cwd(body)
    minor = False
    return (_last_user_text(body), cwd, body.get("model"), minor)


def _parse_openai_response(body):
    try:
        return extract_text((body["choices"][0].get("message") or {}).get("content"))[0]
    except (KeyError, IndexError, TypeError):
        return ""


def _parse_responses_response(body):
    parts = []
    for item in body.get("output") or []:
        if (isinstance(item, dict) and item.get("type") == "message"
                and item.get("role", "assistant") == "assistant"):
            text, _ = extract_text(item.get("content"))
            if text:
                parts.append(text)
    return "\n".join(parts) or body.get("output_text") or ""


def _gemini_text(parts):
    return "".join(p["text"] for p in parts
                   if isinstance(p, dict) and isinstance(p.get("text"), str)
                   and not p.get("thought"))


def _parse_gemini_response(body):
    if isinstance(body, list):  # non-SSE streaming transport
        return "".join(_parse_gemini_response(chunk) for chunk in body)
    candidates = body.get("candidates") or []
    if not candidates:
        return ""
    return _gemini_text((candidates[0].get("content") or {}).get("parts") or [])


_EXTERNAL_CALL_TYPES = {"function_call", "custom_tool_call", "computer_call", "local_shell_call"}


def _tool_response(body):
    """An intermediate tool step is forwarded, but is not a final Q/A turn."""
    if isinstance(body, list):
        return any(_tool_response(item) for item in body)
    if body.get("stop_reason") == "tool_use":
        return True
    if any(b.get("type") == "tool_use" for b in body.get("content", []) if isinstance(b, dict)):
        return True
    for choice in body.get("choices") or []:
        message = choice.get("message") or {}
        if message.get("tool_calls") or message.get("function_call") or choice.get("finish_reason") in ("tool_calls", "function_call"):
            return True
    if any(item.get("type") in _EXTERNAL_CALL_TYPES for item in body.get("output", []) if isinstance(item, dict)):
        return True
    for candidate in body.get("candidates") or []:
        if any(part.get("functionCall") for part in (candidate.get("content") or {}).get("parts", [])):
            return True
    return False


def _protocol(path):
    path = urlsplit(path).path.rstrip("/")
    if path.endswith("/messages"):
        return "anthropic"
    if path.endswith("/chat/completions"):
        return "openai"
    if path.endswith("/responses"):
        return "responses"
    if path.endswith((":generateContent", ":streamGenerateContent")):
        return "gemini"
    return None


# ---------------------------------------------------------------------------
# proxy handler
# ---------------------------------------------------------------------------
class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet; daemon writes agentlog.log
        pass

    def _upstream_and_path(self):
        incoming = urlsplit(self.path)
        parts = incoming.path.lstrip("/").split("/")
        agent = parts[0] if parts else ""
        if not AGENT_RE.fullmatch(agent):
            raise ValueError("invalid agent name (use letters, digits, _ or -)")
        rest = parts[1:]
        route = load_routes().get(agent) or {}
        if isinstance(route, str):
            route = {"upstream": route}
        if not isinstance(route, dict):
            raise ValueError("invalid route for " + agent)
        upstream = route.get("upstream")
        if not upstream and rest and ("." in rest[0] or rest[0].split(":")[0] == "localhost") and HOST_RE.fullmatch(rest[0]):
            host = rest[0]
            scheme = "http" if host.split(":")[0] in ("127.0.0.1", "localhost") else "https"
            upstream = scheme + "://" + host
            rest = rest[1:]
        if not upstream:
            host = DEFAULT_UPSTREAMS.get(agent)
            upstream = "https://" + host if host else None
        if not upstream:
            return agent, None, "", route.get("cwd")
        target = urlsplit(upstream)
        if (target.scheme not in ("http", "https") or not target.hostname
                or target.username or target.password or target.query or target.fragment):
            raise ValueError("upstream must be an http(s) URL without credentials or query")
        # Validate the port here, before attempting to forward.
        target.port
        path = target.path.rstrip("/") + "/" + "/".join(rest)
        fwd_path = urlunsplit(("", "", path, incoming.query, ""))
        return agent, target, fwd_path, route.get("cwd")

    def _read_body(self):
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks = []
            while True:
                line = self.rfile.readline(65536).strip()
                try:
                    n = int(line.split(b";")[0], 16)
                except ValueError:
                    break
                if n == 0:
                    self.rfile.readline(65536)
                    break
                chunks.append(self.rfile.read(n))
                self.rfile.readline(65536)
            return b"".join(chunks)
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n > 0 else b""

    @staticmethod
    def _is_recordable(path):
        return _protocol(path) is not None

    @staticmethod
    def _is_anthropic(path):
        return _protocol(path) == "anthropic"

    def do_POST(self):
        self._forward()

    def do_GET(self):
        self._forward()

    def do_PUT(self):
        self._forward()

    def do_DELETE(self):
        self._forward()

    def do_PATCH(self):
        self._forward()

    def do_OPTIONS(self):
        self._forward()

    def _forward(self):
        try:
            agent, target, fwd_path, route_cwd = self._upstream_and_path()
        except (ValueError, TypeError) as exc:
            write_log("[proxy-route-error] " + str(exc), "ERROR")
            self.close_connection = True
            self._respond_error(400, "agentlog proxy: " + str(exc))
            return
        body = self._read_body()
        if not target:
            self._respond_error(404, "agentlog proxy: no upstream for /"
                                + agent + "/ - use /" + agent + "/<host>/...")
            return

        # --- prep recording context ---
        rec = None
        if self.command == "POST" and self._is_recordable(fwd_path):
            try:
                req = json.loads(body.decode("utf-8"))
                protocol = _protocol(fwd_path)
                if protocol == "anthropic":
                    user, cwd, model, minor = _parse_anthropic_request(req)
                    parser = _AnthropicStream()
                elif protocol == "gemini":
                    user = ""
                    for message in reversed(req.get("contents") or []):
                        if message.get("role", "user") == "user":
                            user = _gemini_text(message.get("parts") or [])
                            if user:
                                break
                    cwd = _extract_cwd(req)
                    model = urlsplit(fwd_path).path.rsplit("/", 1)[-1].split(":")[0]
                    minor = False
                    parser = _GeminiStream()
                else:
                    user, cwd, model, minor = _parse_openai_request(req)
                    parser = _ResponsesStream() if protocol == "responses" else _OpenAIStream()
                cwd = unquote(self.headers.get("X-Agentlog-Cwd") or "") or cwd or route_cwd
                rec = {"user": user, "cwd": cwd, "model": model,
                       "minor": minor, "parser": parser}
            except Exception:
                rec = None  # unparsable body: forward untouched

        # --- forward ---
        hdrs = {}
        for k, v in self.headers.items():
            if k.lower() in ("host", "connection", "accept-encoding",
                             "content-length", "transfer-encoding",
                             "proxy-connection", "keep-alive", "x-agentlog-cwd"):
                continue
            hdrs[k] = v
        hdrs["Host"] = target.netloc
        hdrs["Accept-Encoding"] = "identity"
        try:
            if target.scheme == "http":
                # plain HTTP loopback: lets tests (or local gateways) plug in
                conn = http.client.HTTPConnection(
                    target.hostname, target.port, timeout=600)
            else:
                conn = http.client.HTTPSConnection(
                    target.hostname, target.port, timeout=600,
                    context=ssl.create_default_context())
            conn.request(self.command, fwd_path, body=body, headers=hdrs)
            resp = conn.getresponse()
        except Exception as e:
            if "conn" in locals():
                conn.close()
            self._respond_error(502, "agentlog proxy: upstream error: " + str(e))
            write_log("[proxy-upstream-error] agent=" + agent, "ERROR", exc_info=True)
            return

        # Failed upstream calls are retried by many CLIs; do not log them as Q/A.
        if not 200 <= resp.status < 300:
            rec = None
            write_log("[proxy-response] agent=%s status=%s method=%s path=%s" % (
                agent, resp.status, self.command, urlsplit(fwd_path).path), "WARNING")

        # --- relay response (recording when applicable) ---
        resp_headers = [(k, v) for k, v in resp.getheaders()
                        if k.lower() not in ("connection", "content-length",
                                             "transfer-encoding", "keep-alive")]
        ctype = (resp.getheader("Content-Type") or "").lower()
        streaming = "text/event-stream" in ctype
        self.send_response(resp.status)
        for k, v in resp_headers:
            self.send_header(k, v)
        if streaming:
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
        else:
            data = resp.read()
            if rec is not None:
                data = self._record_buffered(agent, rec, fwd_path, data)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            try:
                conn.close()
            except Exception:
                pass
            return

        if streaming:
            buf = bytearray()
            try:
                while True:
                    chunk = resp.read1(65536)
                    if not chunk:
                        break
                    self._write_chunk(bytes(chunk))
                    if rec is not None:
                        buf.extend(chunk)
                        self._feed_sse(rec, buf)
            except Exception:
                pass
            self._write_chunk(b"")  # terminating chunk
            if rec is not None:
                self._finish_stream(agent, rec, buf)
        try:
            conn.close()
        except Exception:
            pass

    # -- chunked writer ----------------------------------------------------
    def _write_chunk(self, chunk):
        if chunk:
            self.wfile.write(("%X\r\n" % len(chunk)).encode() + chunk + b"\r\n")
        else:
            self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    # -- recording helpers ---------------------------------------------------
    def _feed_sse(self, rec, buf):
        # Parse complete SSE events out of buf and feed the stream parser.
        # Only new events are consumed; buf keeps the (possibly incomplete)
        # tail. buf is a bytearray, mutated in place.
        parser = rec["parser"]
        while True:
            separator = re.search(br"\r?\n\r?\n", buf)
            if separator is None:
                break
            raw = bytes(buf[:separator.start()])
            del buf[:separator.end()]
            payload = b"\n".join(line[5:].lstrip() for line in raw.splitlines()
                                  if line.startswith(b"data:"))
            if not payload or payload == b"[DONE]":
                continue
            try:
                parser.feed_event(json.loads(payload.decode("utf-8")))
            except (ValueError, TypeError, AttributeError, KeyError):
                pass

    def _finish_stream(self, agent, rec, buf):
        try:
            self._feed_sse(rec, buf + b"\n\n")  # trailing event w/o separator
        except Exception:
            pass
        if getattr(rec["parser"], "tool_turn", False):
            return
        record_turn(agent, rec["cwd"], rec["user"],
                    rec["parser"].result(), rec["model"], rec["minor"])

    def _record_buffered(self, agent, rec, fwd_path, data):
        try:
            body = json.loads(data.decode("utf-8"))
            if _tool_response(body):
                return data
            if self._is_anthropic(fwd_path):
                text = _parse_anthropic_response(body)
            elif _protocol(fwd_path) == "responses":
                text = _parse_responses_response(body)
            elif _protocol(fwd_path) == "gemini":
                text = _parse_gemini_response(body)
            else:
                text = _parse_openai_response(body)
            record_turn(agent, rec["cwd"], rec["user"], text,
                        rec["model"], rec["minor"])
        except Exception:
            pass
        return data

    def _respond_error(self, code, msg):
        payload = json.dumps({"error": {"message": msg}}).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


_server = None


def serve(port=None):
    # Start the proxy server (blocking). Called from a daemon thread.
    global _server
    if _server is not None:
        return
    srv = ThreadingHTTPServer(("127.0.0.1", port or PROXY_PORT), ProxyHandler)
    srv.daemon_threads = True
    _server = srv
    srv.serve_forever(poll_interval=0.5)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else PROXY_PORT
    print("agentlog proxy listening on http://127.0.0.1:%d" % port)
    print("route form: http://127.0.0.1:%d/<agent>[/<upstream-host>]/..." % port)
    serve(port)

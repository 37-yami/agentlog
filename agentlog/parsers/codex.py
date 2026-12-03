"""Codex rollout transcripts (session_meta / response_item / event_msg)."""
import json
import os

from ..extract import extract_text, resolve_cwd
from ..timeutil import parse_ts


def codex_identity(path):
    """Identify mirrored rollouts without parsing the whole conversation.

    CLI is authoritative when the same session is present in both CLI and IDE
    stores. Within the same origin, discovery chooses the newest full snapshot.
    An IDE-only session remains eligible for capture.
    """
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for _ in range(8):
                line = fh.readline()
                if not line:
                    break
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(event, dict) or event.get("type") != "session_meta":
                    continue
                payload = event.get("payload") or {}
                source = payload.get("source")
                source = source.casefold() if isinstance(source, str) else ""
                originator = str(payload.get("originator") or "").casefold()
                if source in ("cli", "exec", "terminal", "command-line"):
                    priority = 2
                elif source in ("vscode", "ide", "desktop", "app-server"):
                    priority = 1
                elif originator in ("codex_cli_rs", "codex-tui", "codex_cli"):
                    priority = 2
                else:
                    priority = 0
                sid = payload.get("id")
                return (sid if isinstance(sid, str) else None), priority, source
    except (OSError, AttributeError):
        pass
    return None, 0, ""


def parse_codex(path):
    """Read canonical response items, using old UI events only as a fallback.

    Codex can store the same message in both forms. Never concatenate those
    two representations, or every turn in older rollouts appears twice.
    """
    cwd = sid = start = None
    messages = []
    events = []
    pending_thinking = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        for line in fh:
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if not isinstance(event, dict):
                continue
            payload = event.get("payload")
            if not isinstance(payload, dict):
                continue
            kind = event.get("type")
            ts = parse_ts(event.get("timestamp"))
            start = start or ts
            if kind == "session_meta":
                cwd = payload.get("cwd") or cwd
                sid = payload.get("id") or sid
            elif kind == "turn_context":
                cwd = cwd or payload.get("cwd")
            elif kind == "response_item":
                role = payload.get("role")
                if payload.get("type") == "message" and role in ("user", "assistant"):
                    text, thinking = extract_text(payload.get("content"))
                    # Environment and AGENTS.md injections use the user role.
                    if role == "user" and text.startswith((
                            "<environment_context>", "<permissions instructions>",
                            "# AGENTS.md instructions for ")):
                        continue
                    if text or thinking:
                        if role == "assistant" and pending_thinking:
                            thinking = "\n".join(pending_thinking + ([thinking] if thinking else []))
                            pending_thinking.clear()
                        messages.append((ts, role, text, thinking))
                elif payload.get("type") == "reasoning":
                    # Only the readable summary, never encrypted_content.
                    summary = payload.get("summary") or []
                    text, _ = extract_text(summary)
                    if text:
                        pending_thinking.append(text)
            elif kind == "event_msg":
                role = {"user_message": "user", "agent_message": "assistant"}.get(
                    payload.get("type"))
                text = payload.get("message")
                if role and isinstance(text, str) and text.strip():
                    events.append((ts, role, text.strip(), ""))
    # Some early versions have only event_msg, sometimes for just one role.
    roles = {m[1] for m in messages if m[2]}
    messages.extend(m for m in events if m[1] not in roles)
    messages.sort(key=lambda m: (m[0] is None, m[0]))
    return (resolve_cwd(cwd, os.path.basename(os.path.dirname(path))),
            sid, None, start, messages)

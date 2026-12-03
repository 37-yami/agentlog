"""Codex rollout transcripts (session_meta / response_item / event_msg)."""
import json
import os
from difflib import SequenceMatcher
from collections import Counter

from ..extract import extract_text, resolve_cwd
from ..timeutil import parse_ts
from ..clients import CODEX_CLI, CODEX_IDE, codex_client_label


def codex_identity(path, client_overrides=None):
    """Identify mirrored rollouts without parsing the whole conversation.

    CLI is authoritative when the same session is present in both CLI and IDE
    stores. Within the same origin, discovery ranks the newest snapshot first.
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
                sid = payload.get("id")
                override = (client_overrides or {}).get(sid) if isinstance(sid, str) else None
                cli_origin = originator in ("codex_cli_rs", "codex-tui", "codex_cli")
                if source in ("cli", "exec", "terminal", "command-line"):
                    priority = 2
                elif source in ("vscode", "ide", "desktop", "app-server"):
                    # Some clients write vscode together with a CLI originator.
                    # These fields cannot reliably identify the user's frontend.
                    priority = 0 if cli_origin else 1
                elif cli_origin:
                    priority = 2
                else:
                    priority = 0
                if override in (CODEX_CLI, CODEX_IDE):
                    priority = 2 if override == CODEX_CLI else 1
                return (sid if isinstance(sid, str) else None), priority, source
    except (OSError, AttributeError):
        pass
    return None, 0, ""


def codex_client(path, client_overrides=None):
    _sid, priority, source = codex_identity(path, client_overrides)
    if priority == 1:
        return CODEX_IDE
    if priority == 2:
        return CODEX_CLI
    return "codex"


def parse_codex(path, _message_ids=None):
    """Read canonical response items, using old UI events only as a fallback.

    Codex can store the same message in both forms. Never concatenate those
    two representations, or every turn in older rollouts appears twice.
    """
    cwd = sid = start = None
    messages = []
    events = []
    pending_thinking = []
    message_ids = {}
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
                        mid = payload.get("id")
                        message_ids[id(messages[-1])] = mid if isinstance(mid, str) else None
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
    if _message_ids is not None:
        _message_ids.extend(message_ids.get(id(m)) for m in messages)
    return (resolve_cwd(cwd, os.path.basename(os.path.dirname(path))),
            sid, None, start, messages)


def merge_codex_copies(paths, client_overrides=None):
    """Prefer CLI for shared messages, retain IDE-only continuations.

    Paths arrive in authority order. Stable message IDs align changed copies;
    old rollouts without IDs align on role/text. A conflicting mirrored answer
    keeps the primary copy, while inserted turns remain part of the session.
    """
    primary = None
    messages, identifiers, clients = [], [], []
    failure = None
    for path in paths:
        ids = []
        try:
            parsed = parse_codex(path, ids)
        except (OSError, ValueError) as exc:
            failure = exc
            from ..diagnostics import write_log
            write_log("[codex-copy-read-error] " + str(path), "ERROR", exc_info=True)
            continue
        if primary is None:
            primary = parsed
            messages, identifiers = list(parsed[4]), ids
            if messages:
                clients.append(codex_client(path, client_overrides))
            continue
        primary = (primary[0] or parsed[0], primary[1] or parsed[1], primary[2] or parsed[2],
                   primary[3] or parsed[3], primary[4])
        incoming = parsed[4]
        common_ids = set(i for i in identifiers if i) & set(i for i in ids if i)
        def keys(items, keys):
            return [("id", key) if key and key in common_ids else (m[1], m[2])
                    for m, key in zip(items, keys)]
        left, right = keys(messages, identifiers), keys(incoming, ids)
        extra = []
        for kind, a, b, c, d in SequenceMatcher(None, left, right, autojunk=False).get_opcodes():
            if kind == "insert":
                extra.extend(range(c, d))
            elif kind == "replace":
                # Conflicting mirrored text is subordinate to CLI. New user
                # turns following it are genuine continuation, not a mirror.
                old_users = Counter(m[2] for m in messages[a:b] if m[1] == "user")
                for i in range(c, d):
                    role, text = incoming[i][1:3]
                    if role == "user":
                        if old_users[text]:
                            old_users[text] -= 1
                        else:
                            extra.extend(range(i, d))
                            break
        if extra:
            messages.extend(incoming[i] for i in extra)
            identifiers.extend(ids[i] for i in extra)
            clients.append(codex_client(path, client_overrides))
            ordered = sorted(zip(messages, identifiers), key=lambda pair: (pair[0][0] is None, pair[0][0]))
            messages, identifiers = map(list, zip(*ordered))
    if primary is None:
        if failure:
            raise failure
        raise ValueError("No Codex transcript sources")
    return (*primary[:4], messages), codex_client_label(clients)
